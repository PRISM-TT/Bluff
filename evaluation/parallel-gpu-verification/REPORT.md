# Small parallel CUDA verification

12 teams, five appearances each, **15 scored games**. All teams use the same basic CUDA ML image.
One deck, four players, two workers, position scores 5 / 3 / 2 / 1. Total points: 165.

Event time (including participant preflight): 291.5 seconds.
Faults: 0; fallbacks: 0.

| Team | Points | Leader % | 1st / 2nd / 3rd / 4th |
|---|---:|---:|---|
| team#11 | 19 | 100.0% | 3 / 1 / 0 / 1 |
| team#10 | 16 | 84.2% | 2 / 1 / 1 / 1 |
| team#12 | 16 | 84.2% | 2 / 1 / 1 / 1 |
| team#6 | 15 | 78.9% | 1 / 3 / 0 / 1 |
| team#7 | 15 | 78.9% | 2 / 1 / 0 / 2 |
| team#9 | 15 | 78.9% | 1 / 2 / 2 / 0 |
| team#5 | 14 | 73.7% | 1 / 1 / 3 / 0 |
| team#1 | 13 | 68.4% | 1 / 1 / 2 / 1 |
| team#4 | 12 | 63.2% | 1 / 1 / 1 / 2 |
| team#8 | 12 | 63.2% | 1 / 1 / 1 / 2 |
| team#2 | 9 | 47.4% | 0 / 1 / 2 / 2 |
| team#3 | 9 | 47.4% | 0 / 1 / 2 / 2 |

## GPU and game concurrency

**Eight initialized CUDA model containers coexisted on the RTX 4050.** Each reported CUDA self-test success.
Linux NVIDIA telemetry listed eight compute contexts. Container PID namespaces report each Python process as PID 1;
the independent Docker container identities and CUDA checkpoints establish the separate instances.
A barrier dispatched eight SDK inference requests; all eight request time intervals overlapped and returned CUDA checkpoints.
Scored games also overlapped: 8 live participant containers, proving two four-player games were active.
This verifies concurrent GPU access and requests. The driver schedules kernels; it does not prove simultaneous kernel execution.
All twelve teams received GPU access over their five games; the configured concurrent capacity is eight, not twelve.

## Load and safety

Peak GPU temperature: **55 C**; abort cutoff: 80 C. No abort conditions.
Peak observed GPU memory: 997 MiB; sampled GPU utilization: 17%.
Peak combined agent RAM: 3.52 GiB; host RAM: 15.32 GiB.
Host CPU mean/peak: 51.2% / 73.8% (includes other applications).
Host physical RAM briefly approached its 15.65 GiB capacity; keep this laptop at the tested two-game concurrency.
Load/concurrency sampling errors: 0 / 0.
Eight one-core agents have 768 MiB RAM and a 512 MiB PyTorch allocator budget each.
The host admits 6 GiB agent RAM and reserves at most 80% of physical GPU memory.
CUDA contexts/libraries are outside the PyTorch allocator limit; arbitrary participant CUDA memory is not hardware isolated.
Small kernels can complete between utilization samples; memory, CUDA checkpoints and request timings provide access evidence.

## Scheduling and interpretation

The ordinary randomized quota scheduler is used with a fresh secret seed and balanced seat exposure (2/1/1/1 per team).
Opponent coverage: 63 / 66 possible pairs.
Five games per identical model copy are an infrastructure smoke test, not evidence of model quality.

## Reproduce

From the Bluff repository in PowerShell (Windows Docker Desktop with NVIDIA GPU support):

```powershell
$env:BLUFF_LOAD_OUTPUT = Join-Path $PWD "evaluation/gpu-parallel-fresh-run"
python evaluation/prepare_parallel_gpu.py
python evaluation/run_parallel_gpu.py > evaluation/parallel-gpu-console.log 2>&1
python evaluation/report_parallel_gpu.py
```

Use a fresh output directory for a new scored run. The harness refuses to replace an existing frozen round.
The preparation uses cached CUDA weights and a temporary local registry; it does not publish images externally.
Raw evidence: event.json, image.json, gpu-concurrency-proof.json, concurrency-samples.jsonl,
load-samples.jsonl, gpu-watchdog.jsonl, round/private-plan.json, results, traces and aggregate.json.
Cleanup confirmed: no participant or temporary registry containers remain; persistent resource leases are empty.
Source changes: ML GPU budget build argument; watchdog log-path parameter; preparation/run/report helpers.
The source helpers and aggregate summary accompany this PR. Hidden traces, seeds and raw logs remain local.
