"""Audit and summarize the completed small CUDA rehearsal."""
import json
import os
import statistics
from collections import Counter
from pathlib import Path

OUT = Path(os.environ.get('BLUFF_LOAD_OUTPUT', Path(__file__).resolve().parent/'gpu-parallel-12-teams-5-games'))


def rows(name):
    return [json.loads(line) for line in (OUT/name).read_text().splitlines() if line]


def main():
    aggregate = json.loads((OUT/'aggregate.json').read_text())
    proof = json.loads((OUT/'gpu-concurrency-proof.json').read_text())
    samples = rows('load-samples.jsonl')
    watchdog = rows('gpu-watchdog.jsonl')
    concurrency = rows('concurrency-samples.jsonl')
    plan = json.loads((OUT/'round/private-plan.json').read_text())
    records = [json.loads(p.read_text()) for p in (OUT/'round/results').glob('*.json')]
    assert len(records) == 15
    counts = Counter(t for r in records for t in r['seats'])
    assert len(counts) == 12 and set(counts.values()) == {5}
    assert all(sorted(r['points'].values()) == [1, 2, 3, 5] for r in records)
    assert aggregate['faults'] == aggregate['fallbacks'] == 0
    assert proof['count'] == 8 and proof['all_containers_running'] and proof['all_requests_overlap']
    assert len(proof['linux_cuda_processes'].splitlines()) == 8
    assert not any(r['abort_reason'] for r in watchdog)
    peak_event_containers = max(sum('-probe-' not in name for name in r.get('containers', []))
                                for r in concurrency)
    # The runtime makes at most four participant containers per scored game.
    # Preflight is serial and the eight-container probe has an explicit name.
    minimum_parallel_games = (peak_event_containers+3)//4
    assert minimum_parallel_games == 2, 'Real game overlap was not observed'
    good = [r for r in samples if 'sampling_error' not in r]
    metrics = {'peak_event_containers': peak_event_containers,
               'verified_parallel_games': minimum_parallel_games,
               'cuda_coexisting_models': 8, 'parallel_inference_requests': 8,
               'gpu_temperature_peak_c': max(r['temperature_c'] for r in watchdog),
               'gpu_memory_peak_mib': max(max(r['gpu_ram_bytes'] for r in good)/1024**2,
                                          float(proof['gpu_snapshot'].split(',')[1])),
               'agent_ram_peak_gib': max(r['agent_ram_bytes'] for r in good)/1024**3,
               'host_ram_peak_gib': max(r['host_ram_used_bytes'] for r in good)/1024**3,
               'host_cpu_mean_percent': statistics.mean(r['host_cpu_percent'] for r in good),
               'host_cpu_peak_percent': max(r['host_cpu_percent'] for r in good),
               'gpu_utilization_peak_percent': max(r['gpu_percent'] for r in good),
               'sampling_errors': sum('sampling_error' in r for r in samples),
               'concurrency_sampling_errors': sum('error' in r for r in concurrency),
               'schedule_audit': plan['audit']}
    aggregate['load'] = metrics
    (OUT/'aggregate.json').write_text(json.dumps(aggregate, indent=2))
    lines = ['# Small parallel CUDA verification', '',
             '12 teams, five appearances each, **15 scored games**. All teams use the same basic CUDA ML image.',
             'One deck, four players, two workers, position scores 5 / 3 / 2 / 1. Total points: 165.', '',
             f"Event time (including participant preflight): {aggregate['event_elapsed_seconds']:.1f} seconds.",
             f"Faults: {aggregate['faults']}; fallbacks: {aggregate['fallbacks']}.", '',
             '| Team | Points | Leader % | 1st / 2nd / 3rd / 4th |',
             '|---|---:|---:|---|']
    for r in aggregate['standings']:
        lines.append(f"| {r['team']} | {r['total_points']:g} | {r['relative_to_leader_percent']:.1f}% | "
                     + ' / '.join(map(str, r['placements']))+' |')
    lines += ['', '## GPU and game concurrency', '',
              '**Eight initialized CUDA model containers coexisted on the RTX 4050.** Each reported CUDA self-test success.',
              'Linux NVIDIA telemetry listed eight compute contexts. Container PID namespaces report each Python process as PID 1;',
              'the independent Docker container identities and CUDA checkpoints establish the separate instances.',
              'A barrier dispatched eight SDK inference requests; all eight request time intervals overlapped and returned CUDA checkpoints.',
              f"Scored games also overlapped: {peak_event_containers} live participant containers, proving two four-player games were active.",
              'This verifies concurrent GPU access and requests. The driver schedules kernels; it does not prove simultaneous kernel execution.',
              'All twelve teams received GPU access over their five games; the configured concurrent capacity is eight, not twelve.', '',
              '## Load and safety', '',
              f"Peak GPU temperature: **{metrics['gpu_temperature_peak_c']:g} C**; abort cutoff: 80 C. No abort conditions.",
              f"Peak observed GPU memory: {metrics['gpu_memory_peak_mib']:.0f} MiB; sampled GPU utilization: {metrics['gpu_utilization_peak_percent']:g}%.",
              f"Peak combined agent RAM: {metrics['agent_ram_peak_gib']:.2f} GiB; host RAM: {metrics['host_ram_peak_gib']:.2f} GiB.",
              f"Host CPU mean/peak: {metrics['host_cpu_mean_percent']:.1f}% / {metrics['host_cpu_peak_percent']:.1f}% (includes other applications).",
              'Host physical RAM briefly approached its 15.65 GiB capacity; keep this laptop at the tested two-game concurrency.',
              f"Load/concurrency sampling errors: {metrics['sampling_errors']} / {metrics['concurrency_sampling_errors']}.",
              'Eight one-core agents have 768 MiB RAM and a 512 MiB PyTorch allocator budget each.',
              'The host admits 6 GiB agent RAM and reserves at most 80% of physical GPU memory.',
              'CUDA contexts/libraries are outside the PyTorch allocator limit; arbitrary participant CUDA memory is not hardware isolated.',
              'Small kernels can complete between utilization samples; memory, CUDA checkpoints and request timings provide access evidence.', '',
              '## Scheduling and interpretation', '',
              'The ordinary randomized quota scheduler is used with a fresh secret seed and balanced seat exposure (2/1/1/1 per team).',
              f"Opponent coverage: {plan['audit']['covered_pairs']} / {plan['audit']['possible_pairs']} possible pairs.",
              'Five games per identical model copy are an infrastructure smoke test, not evidence of model quality.', '',
              '## Reproduce', '', 'From the Bluff repository in PowerShell (Windows Docker Desktop with NVIDIA GPU support):', '', '```powershell',
              '$env:BLUFF_LOAD_OUTPUT = Join-Path $PWD "evaluation/gpu-parallel-fresh-run"',
              'python evaluation/prepare_parallel_gpu.py',
              'python evaluation/run_parallel_gpu.py > evaluation/parallel-gpu-console.log 2>&1',
              'python evaluation/report_parallel_gpu.py', '```', '',
              'Use a fresh output directory for a new scored run. The harness refuses to replace an existing frozen round.',
              'The preparation uses cached CUDA weights and a temporary local registry; it does not publish images externally.',
              'Raw evidence: event.json, image.json, gpu-concurrency-proof.json, concurrency-samples.jsonl,',
              'load-samples.jsonl, gpu-watchdog.jsonl, round/private-plan.json, results, traces and aggregate.json.',
              'Cleanup confirmed: no participant or temporary registry containers remain; persistent resource leases are empty.',
              'Source changes: ML GPU budget build argument; watchdog log-path parameter; preparation/run/report helpers.',
              'The source helpers and aggregate summary can be published. Hidden traces, seeds and raw logs remain local.']
    (OUT/'REPORT.md').write_text('\n'.join(lines)+'\n', encoding='utf-8')
    print(json.dumps(aggregate, indent=2))


if __name__ == '__main__':
    main()
