"""Resumable organizer runtime: frozen Docker entries play other entries."""
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from dataclasses import asdict, replace
import argparse
import hashlib
import json
from pathlib import Path
import secrets
import uuid
import os

from . import engine, protocol
from .local_runner import AgentProcess, CleanupError
from .match_worker import run_docker_match
from .replay import atomic_write_json, organizer_trace
from .resources import ResourceLimits, ResourcePool
from .scheduler import build_schedule, audit_schedule
from .submissions import inspect_image, docker_run_command, docker_available


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def runtime_fingerprint():
    return digest({p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                   for p in sorted(Path(__file__).parent.glob('*.py'))})


def preflight(submission, config, pool):
    """Exercise initialize/place/challenge/done under the real Docker boundary."""
    lease = pool.acquire([submission.limits])
    if lease is None:
        raise RuntimeError('preflight host resources unavailable')
    token, devices = lease
    process = None
    try:
        process = AgentProcess(docker_run_command(submission.image, 0, submission.limits,
                                                 bool(submission.limits.gpu_bytes), devices[0]))
        fixture = replace(config, max_turns=2)
        state = engine.new_game(fixture, 173)
        state.current_seat = 0
        game_id = uuid.uuid4().hex
        counter = 0
        checkpoint = None
        def exchange(message, kind, timeout):
            response = process.request(message, timeout)
            error = protocol.validate_agent_response(response, kind, message['request_id'])
            if error:
                raise ValueError(error)
            return response
        def rid():
            nonlocal counter
            counter += 1
            return protocol.make_request_id(game_id, counter)
        reply = exchange(protocol.build_initialize(game_id, 0, rid(), 2, config=fixture.to_dict()),
                         'ready', submission.limits.startup_seconds)
        checkpoint = reply.get('agent_state')
        report = {'ready_state': checkpoint, 'action_states': []}
        decision = engine.next_decision(state)
        reply = exchange(protocol.build_act(game_id, rid(), engine.observe(state, 0), checkpoint),
                         'action', submission.limits.decision_seconds)
        action = engine.decode_action(state, decision, reply['action'])
        checkpoint = reply.get('agent_state', checkpoint)
        report['action_states'].append(checkpoint)
        assert engine.step(state, decision, action).ok
        while state.phase == engine.CHALLENGE:
            decision = engine.next_decision(state)
            assert engine.step(state, decision, engine.EngineAction('accept')).ok
        decision = engine.next_decision(state)
        hand = engine.observe(state, decision.seat)['hand']
        assert engine.step(state, decision, engine.EngineAction('place', (hand[0]['card_ref'],), hand[0]['rank'])).ok
        while state.phase == engine.CHALLENGE:
            decision = engine.next_decision(state)
            if decision.seat == 0:
                reply = exchange(protocol.build_act(game_id, rid(), engine.observe(state, 0), checkpoint),
                                 'action', submission.limits.decision_seconds)
                action = engine.decode_action(state, decision, reply['action'])
                checkpoint = reply.get('agent_state', checkpoint)
                report['action_states'].append(checkpoint)
            else:
                action = engine.EngineAction('accept')
            assert engine.step(state, decision, action).ok
        exchange(protocol.build_game_over(game_id, rid(), state.outcome.to_dict(), engine.observe(state, 0)),
                 'done', submission.limits.decision_seconds)
        report['lifecycle_passed'] = True
        return report
    finally:
        try:
            if process:
                process.close()
        except CleanupError:
            raise  # Quarantine the reservation until operator cleanup.
        else:
            pool.release(token)


def scoreboard(results, teams):
    rows = []
    for team in teams:
        games = [r for r in results if team in r['points']]
        total = sum(r['points'][team] for r in games)
        rows.append({'team': team, 'games': len(games), 'total_points': total,
                     'mean_points': total / len(games) if games else 0.,
                     'wins': sum(r['winner'] == team for r in games),
                     'fallbacks': sum(r['fallbacks'].get(team, 0) for r in games)})
    for row in rows:
        row['rank'] = 1 + sum(other['mean_points'] > row['mean_points'] for other in rows)
    return sorted(rows, key=lambda row: (-row['mean_points'], row['team']))


def run_event(manifest, output):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    lock = output / '.event.lock'
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as exc:
        raise RuntimeError('event directory locked; verify prior worker is stopped before removing stale .event.lock') from exc
    try:
        with os.fdopen(fd, 'w') as stream:
            stream.write(str(os.getpid()))
        return _run_event(manifest, output)
    finally:
        lock.unlink()


def _run_event(manifest, output):
    if not docker_available():
        raise RuntimeError('Docker CLI and a running Linux Docker daemon are required')
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    game = dict(manifest.get('game', {}))
    if 'position_points' in game:
        game['position_points'] = tuple(game['position_points'])
    config = engine.GameConfig(**game)
    appearances = manifest.get('appearances', 100)
    entries = manifest['teams']
    teams = [entry['team'] for entry in entries]
    if len(set(teams)) != len(teams):
        raise ValueError('duplicate team identities')
    workers = manifest.get('workers', 1)
    if type(workers) is not int or not 1 <= workers <= 64:
        raise ValueError('workers must be integer from 1 to 64')
    policy = ResourceLimits(**manifest.get('agent_policy', {}))
    host = manifest['host']
    pool = ResourcePool(**host)
    identity = {'manifest': digest(manifest), 'runtime': runtime_fingerprint()}
    plan_path = output / 'private-plan.json'
    if plan_path.exists():
        plan = json.loads(plan_path.read_text(encoding='utf-8'))
        if plan['identity'] != identity:
            raise ValueError('resume rejected: event configuration or runtime changed')
    else:
        schedule_seed = manifest.get('schedule_seed', secrets.randbits(256))
        schedule = build_schedule(teams, appearances, schedule_seed, config.players)
        plan = {'identity': identity, 'event_id': uuid.uuid4().hex, 'schedule_seed': schedule_seed,
                'config': config.to_dict(), 'games': [asdict(g) for g in schedule],
                'audit': audit_schedule(schedule, teams, appearances, config.players)}
        atomic_write_json(plan_path, plan)
    # Reinspect/preflight every submitted digest, including on resume.
    submissions = {entry['team']: inspect_image(entry['image'], policy) for entry in entries}
    for item in submissions.values():
        preflight(item, config, pool)
    # Fail before launching matches if any complete table cannot fit the host.
    for scheduled in plan['games']:
        token, _ = pool.acquire([submissions[t].limits for t in scheduled['seats']])
        pool.release(token)
    runtime = {'init_timeout': policy.startup_seconds, 'max_restarts': 2,
               'match_timeout': 600., 'stdout_limit': 64 * 1024**2}
    runtime.update(manifest.get('runtime', {}))
    results = []
    pending = []
    plan_id = digest(plan)
    for scheduled in plan['games']:
        path = output / 'results' / f"{scheduled['index']:06}.json"
        if path.exists():
            result = json.loads(path.read_text(encoding='utf-8'))
            if result.get('plan_id') != plan_id or result.get('game') != scheduled['index'] or result.get('seats') != scheduled['seats']:
                raise ValueError('resume result does not match frozen schedule')
            trace_path = output / 'traces' / f"{scheduled['index']:06}.json"
            if not trace_path.exists() or hashlib.sha256(trace_path.read_bytes()).hexdigest() != result['trace_sha256']:
                raise ValueError('accepted result trace missing or altered')
            results.append(result)
        else:
            pending.append(scheduled)

    def play(scheduled):
        game_id = plan['event_id'] + '-g' + str(scheduled['index'])
        images = {seat: submissions[team] for seat, team in enumerate(scheduled['seats'])}
        result = run_docker_match(images, scheduled['seed'], config, policy.decision_seconds,
                                  game_id, resource_pool=pool, **runtime)
        trace_path = output / 'traces' / f"{scheduled['index']:06}.json"
        atomic_write_json(trace_path, organizer_trace(result.state))
        outcome = result.state.outcome
        winner = scheduled['seats'][outcome.placements[0]] if outcome.placements else None
        record = {'plan_id': plan_id, 'game': scheduled['index'], 'seats': scheduled['seats'],
                  'points': {team: outcome.points[seat] for seat, team in enumerate(scheduled['seats'])},
                  'winner': winner, 'outcome': outcome.to_dict(),
                  'fallbacks': {team: result.fallbacks[seat] for seat, team in enumerate(scheduled['seats'])},
                  'faults': result.faults, 'turns': result.state.turn_count,
                  'latencies': {team: result.latencies[seat] for seat, team in enumerate(scheduled['seats'])},
                  'image_ids': {team: submissions[team].image_id for team in scheduled['seats']},
                  'trace_sha256': hashlib.sha256(trace_path.read_bytes()).hexdigest()}
        atomic_write_json(output / 'results' / f"{scheduled['index']:06}.json", record)
        return record

    # Keep only workers futures in memory; persist each accepted result atomically.
    iterator = iter(pending)
    with ThreadPoolExecutor(max_workers=workers) as executor:
        active = {}
        for _ in range(workers):
            item = next(iterator, None)
            if item is not None:
                active[executor.submit(play, item)] = item
        while active:
            done, _ = wait(active, return_when=FIRST_COMPLETED)
            for future in done:
                active.pop(future)
                results.append(future.result())  # infrastructure failure aborts; safe to resume
                print(f"{len(results)}/{len(plan['games'])} games accepted", flush=True)
                atomic_write_json(output / 'standings.json', scoreboard(results, teams))
                item = next(iterator, None)
                if item is not None:
                    active[executor.submit(play, item)] = item
    standings = scoreboard(results, teams)
    atomic_write_json(output / 'standings.json', standings)
    return standings


def main():
    parser = argparse.ArgumentParser(description='Run frozen participant images against one another')
    parser.add_argument('manifest', type=Path)
    parser.add_argument('--output', type=Path, required=True, help='organizer-private directory; also used for resume')
    args = parser.parse_args()
    print(json.dumps(run_event(json.loads(args.manifest.read_text(encoding='utf-8')), args.output), indent=2))


if __name__ == '__main__':
    main()
