# Historical Docker installation and verification

This records verification of the earlier PR on a Windows/CUDA host. It is not
validation of the port onto the current parallel runtime. The supported organizer
host for this port is POSIX; rerun the verification helpers on a Linux/CUDA host
before publishing a hardware validation claim.

Docker Desktop was installed per user with its WSL 2 backend using the official
installer, after verifying a valid Docker Inc Authenticode signature. The
installation script is `evaluation/install_docker.ps1`. Docker Desktop and its
Linux engine were started successfully without a reboot.

Run `uv run --locked python evaluation/verify_docker.py` from the repository root with Docker
Desktop running. The helper adds the per-user Docker CLI directory to its own
PATH. It builds the existing own and benchmark participants, SDK wrappers for
heuristic/random policies, and the new basic CUDA ML participant.
For another fresh verification use `--output evaluation/docker-verification-2`;
the helper rejects an already frozen round before rebuilding anything.

To resume the recorded round in the current Windows shell:

```powershell
$env:PATH = "$env:LOCALAPPDATA\Programs\DockerDesktop\resources\bin;" + $env:PATH
$env:PYTHONPATH = "$PWD\src"
uv run --locked python -m triad_bluff.event evaluation/docker-verification/event.json --output evaluation/docker-verification/round
```

The CPU images use build-time labels for 256 MiB RAM / 64 MiB scratch; defaults
in the existing Dockerfiles remain 4 GiB / 1 GiB. The ML image requests 2 GiB RAM,
128 MiB scratch and a GPU with at least 1 GiB. The verification runtime reserves
4 CPUs, 4 GiB aggregate RAM, 1 GiB scratch and one exclusive NVIDIA GPU. This
fits the WSL engine's approximately 7.6 GiB RAM allocation on this 16 GiB laptop.

The helper starts a uniquely named registry on a randomly assigned loopback
port, pushes the builds locally to establish immutable repository digests, and
removes that registry in `finally`. Images remain available in Docker locally;
nothing is pushed to an external account. Build logs, image digests, system
metadata, training metrics, preflight GPU evidence, the frozen event manifest,
private schedule, game results, traces and standings are under
`evaluation/docker-verification/`.

Each image passes initialize/place/challenge/game_over/done preflight using the
official non-root, read-only, network-disabled, resource-limited container
command. Preflight now returns its accepted checkpoints for private audit
evidence, and carries the challenge checkpoint through to game_over. The ML
checkpoint must prove a CUDA self-test and at least two GPU inferences.

Real execution exposed a Docker auto-removal race. Explicit cleanup now retries
only the specific "removal ... already in progress" response within its total
10-second budget. Success or a confirmed missing container is required before
resource release; daemon errors and an expired deadline still quarantine the
allocation. Regression checks cover successful convergence and deadline failure.

The round has five randomized four-player games, exactly four appearances per
agent, and placement points `[5,3,2,1]`. The helper fails verification if any
game has protocol faults or fallback decisions. This is an integration smoke
test; four appearances per agent do not establish relative playing strength.

The frozen `event.json` can be rerun with the normal organizer command to resume
or verify accepted results. To start a fresh round, use a different `--output`
directory. Rebuilding changes image digests; do not substitute new images into
an existing frozen round.

After the initial helper completes, run `uv run --locked python evaluation/check_docker_edges.py`
for eight-player/eight-deck lifecycle checks on all five images, a CUDA-missing
negative test, resume integrity and a check that no agent containers remain.

## Recorded result

The actual five-game round completed on 2026-10-06 with zero faults and zero
fallbacks. Every agent played four games. Placement points were `[5,3,2,1]`.

| Agent | Wins | Total points | Mean points |
|---|---:|---:|---:|
| Own | 2 | 16 | 4.00 |
| ML fixture | 1 | 13 | 3.25 |
| Benchmark | 1 | 11 | 2.75 |
| Heuristic | 1 | 11 | 2.75 |
| Random | 0 | 4 | 1.00 |

CUDA evidence reports `cuda:0`, NVIDIA GeForce RTX 4050 Laptop GPU, PyTorch
`2.6.0+cu124`, CUDA `12.4`, a successful GPU matrix multiplication/network
self-test, and two accepted preflight GPU inferences. Packaged weights SHA-256:
`d3549b5f5bde6e3befe9c341541ee6fef53777a0caf56092147b05ee306a4054`.
Synthetic training used 4,096 samples, 200 steps, seed 42, loss 0.095647 and
97.39% training accuracy; this metric concerns the synthetic teacher only.

All 22 runtime tests passed with the real Docker integration enabled; no tests
were skipped. All five images also passed eight-player/eight-deck SDK preflight.
The ML image failed initialization as intended when CUDA was hidden. Resume
preserved every accepted game result byte-for-byte. No agent containers remain.
The temporary registry container and its own anonymous storage volume were
removed. Five participant images remain in Docker's local image store.

Primary machine-readable evidence: `verification.json`, `additional-checks.json`,
`preflight.json`, `images.json`, `ml-training.json`, `tests.log`, and
`round/standings.json` inside `evaluation/docker-verification/`.
