"""Guarded 12-team/5-appearance CUDA rehearsal and eight-agent access proof."""

import hashlib
import json
import os
import secrets
import subprocess
import sys
import threading
import time
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = Path(os.environ.get('BLUFF_LOAD_OUTPUT', ROOT/'evaluation/gpu-parallel-12-teams-5-games'))
sys.path.insert(0, str(ROOT/'src'))
os.environ['PATH'] = str(Path(os.environ['LOCALAPPDATA'])/'Programs/DockerDesktop/resources/bin')+os.pathsep+os.environ['PATH']
from load_probe import command, monitor
from watchdog_health import supervise_guards

from triad_bluff import engine, event, protocol
from triad_bluff.local_runner import AgentProcess
from triad_bluff.replay import atomic_write_json
from triad_bluff.resources import ResourceLimits, ResourcePool
from triad_bluff.submissions import docker_run_command, inspect_image


def save(name, value):
    atomic_write_json(OUT / name, value)


def observe(stop):
    with (OUT/'concurrency-samples.jsonl').open('w') as stream:
        while not stop.is_set():
            try:
                names = command(['docker', 'ps', '--format', '{{.Names}}']).splitlines()
                names = [n for n in names if n.startswith('triad-bluff-')]
                event_count = sum('-probe-' not in n for n in names)
                stream.write(json.dumps({'timestamp': time.time(), 'containers': names,
                                         'minimum_active_games': (event_count+3)//4})+'\n')
                stream.flush()
            except Exception as exc:  # noqa: BLE001 - record optional observer failures
                stream.write(json.dumps({'timestamp': time.time(), 'error': str(exc)})+'\n')
                stream.flush()
            stop.wait(0.5)


def concurrency_proof(manifest):
    """Keep eight initialized CUDA models alive; dispatch eight SDK acts together."""
    item = inspect_image(manifest['teams'][0]['image'], ResourceLimits(**manifest['agent_policy']))
    pool = ResourcePool(**manifest['host'])
    acquired = pool.acquire([item.limits]*8)
    if acquired is None:
        raise RuntimeError('Eight-agent GPU proof cannot fit the published budgets')
    token, devices = acquired
    agents, ready = [], []
    fixture = engine.GameConfig(players=4, decks=1)
    state = engine.new_game(fixture, 173)
    state.current_seat = 0
    gid = 'probe-' + uuid.uuid4().hex
    try:
        for i in range(8):
            args = docker_run_command(item.image, i, item.limits, True, devices[i], execution_id=gid)
            agent = AgentProcess(args)
            agents.append(agent)
            msg = protocol.build_initialize(gid, 0, f'init-{i}', 2, config=fixture.to_dict())
            reply = agent.request(msg, item.limits.startup_seconds)
            assert protocol.validate_agent_response(reply, 'ready', msg['request_id']) is None
            checkpoint = reply['agent_state']
            assert checkpoint['device'] == 'cuda:0' and checkpoint['cuda_self_test'] is True
            ready.append({'index': i, 'ready_at': time.time(), 'checkpoint': checkpoint,
                          'container': args[args.index('--name')+1], 'gpu': devices[i]})
        names = [r['container'] for r in ready]
        live = json.loads(command(['docker', 'inspect', *names]))
        assert all(c['State']['Running'] for c in live)
        # Linux nvidia-smi sees the CUDA processes in the shared WSL device namespace.
        processes = command(['docker', 'exec', names[0], 'nvidia-smi',
                             '--query-compute-apps=pid,process_name,used_gpu_memory',
                             '--format=csv,noheader,nounits'])
        gpu = command(['nvidia-smi', '--query-gpu=temperature.gpu,memory.used,utilization.gpu',
                       '--format=csv,noheader,nounits'])
        barrier = threading.Barrier(8)

        def act(i):
            msg = protocol.build_act(gid, f'act-{i}', engine.observe(state, 0), ready[i]['checkpoint'])
            barrier.wait(timeout=15)
            started = time.time()
            reply = agents[i].request(msg, item.limits.decision_seconds)
            finished = time.time()
            assert protocol.validate_agent_response(reply, 'action', msg['request_id']) is None
            assert reply['agent_state']['inferences'] == 1
            assert reply['agent_state']['device'] == 'cuda:0'
            return {'index': i, 'started': started, 'finished': finished, 'state': reply['agent_state']}

        with ThreadPoolExecutor(max_workers=8) as workers:
            acts = list(workers.map(act, range(8)))
        evidence = {'count': 8, 'ready': ready, 'snapshot_at': time.time(),
                    'all_containers_running': True, 'linux_cuda_processes': processes,
                    'gpu_snapshot': gpu, 'acts': acts,
                    'all_requests_overlap': max(a['started'] for a in acts) < min(a['finished'] for a in acts),
                    'meaning': 'Eight CUDA model contexts coexist and accept concurrent requests; driver schedules kernels.'}
        save('gpu-concurrency-proof.json', evidence)
        print('CUDA coexistence and eight parallel SDK inference requests verified.', flush=True)
    finally:
        for agent in agents:
            agent.close()
        pool.release(token)
        pool.close()


def main():
    if (OUT/'round/private-plan.json').exists():
        raise RuntimeError('Use a fresh BLUFF_LOAD_OUTPUT directory; this round is already frozen')
    manifest = json.loads((OUT/'event.json').read_text())
    manifest['schedule_seed'] = secrets.randbits(256)
    save('event.json', manifest)
    assert not command(['docker', 'ps', '-q', '--filter', 'name=triad-bluff-'])
    started = time.time()
    run_status = {'started': started, 'pid': os.getpid(), 'status': 'running'}
    save('run-status.json', run_status)
    os.environ['BLUFF_LOAD_OUTPUT'] = str(OUT)
    os.environ['BLUFF_LOAD_CONSOLE'] = str(ROOT/'evaluation/parallel-gpu-console.log')
    safety = [subprocess.Popen([sys.executable, str(ROOT/'evaluation'/script)],
                               creationflags=subprocess.CREATE_NO_WINDOW)
              for script in ('gpu_watchdog.py', 'watchdog_health.py')]
    stop = threading.Event()
    probes = [threading.Thread(target=supervise_guards, args=(OUT, safety, stop, run_status), daemon=True),
              threading.Thread(target=monitor, args=(OUT, stop, 2), daemon=True),
              threading.Thread(target=observe, args=(stop,), daemon=True)]
    for probe in probes:
        probe.start()
    try:
        # Do not touch CUDA until the independent watchdog has a healthy first reading.
        deadline = time.monotonic()+10
        while not (OUT/'gpu-watchdog.jsonl').exists() or not (OUT/'gpu-watchdog.jsonl').stat().st_size:
            if time.monotonic() > deadline:
                raise RuntimeError('GPU watchdog did not become ready')
            time.sleep(0.1)
        concurrency_proof(manifest)
        game_started = time.time()
        print('Starting 15 scored games, two workers, eight shared GPU slots.', flush=True)
        standings = event.run_event(manifest, OUT/'round')
        elapsed = time.time()-game_started
        records = [json.loads(p.read_text()) for p in sorted((OUT/'round/results').glob('*.json'))]
        assert len(records) == 15 and len(standings) == 12
        assert all(r['games'] == 5 for r in standings)
        assert sum(r['total_points'] for r in standings) == 165
        leader = max(r['total_points'] for r in standings)
        for row in standings:
            row['relative_to_leader_percent'] = 100*row['total_points']/leader
            row['placements'] = [sum(r['outcome']['placements'][position] == r['seats'].index(row['team'])
                                      for r in records if row['team'] in r['seats']) for position in range(4)]
        for r in records:
            trace = OUT/'round/traces'/f"{r['game']:06}.json"
            assert hashlib.sha256(trace.read_bytes()).hexdigest() == r['trace_sha256']
        summary = {'games': 15, 'teams': 12, 'appearances_per_team': 5, 'workers': 2,
                   'event_elapsed_seconds': elapsed, 'total_elapsed_seconds': time.time()-started,
                   'faults': sum(len(r['faults']) for r in records),
                   'fallbacks': sum(sum(r['fallbacks'].values()) for r in records),
                   'outcome_reasons': dict(Counter(r['outcome']['reason'] for r in records)),
                   'standings': standings}
        save('aggregate.json', summary)
        save('run-status.json', {**run_status, 'finished': time.time(), 'status': 'completed'})
        print(json.dumps(summary, indent=2), flush=True)
    except BaseException as exc:
        save('run-status.json', {**run_status, 'finished': time.time(), 'status': 'failed',
                                 'error': f'{type(exc).__name__}: {exc}'})
        raise
    finally:
        stop.set()
        for probe in probes:
            probe.join(timeout=20)
        for guard in safety:
            guard.wait(timeout=15)


if __name__ == '__main__':
    main()
