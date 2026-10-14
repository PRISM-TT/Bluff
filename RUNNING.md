# Running and configuring the Bluff event runtime

## Enable GPU sharing without launching an event

`event.shared.json` is already prepared for this laptop: two workers, shared GPU
mode, four GPU-agent slots, 80% usable VRAM, eight reserved CPUs, six GiB RAM,
and a fresh shared host-ledger path. No event was launched with it. Its cached
images retain their previous labels; rebuild the ML image to use the new
PyTorch allocator-budget helper, then replace that image digest in the manifest.

The default remains exclusive allocation. To enable sharing in your local
manifest from the repository root, run these configuration-only commands:

```powershell
$config = Get-Content event.local.json -Raw | ConvertFrom-Json
$config.host | Add-Member -NotePropertyName gpu_mode -NotePropertyValue shared -Force
$config.host | Add-Member -NotePropertyName gpu_max_agents_per_device -NotePropertyValue 4 -Force
$config.host | Add-Member -NotePropertyName gpu_memory_fraction -NotePropertyValue 0.8 -Force
$config.host | Add-Member -NotePropertyName lock_dir -NotePropertyValue "$PWD/event-output/shared-host-resources" -Force
$config.workers = 2
$config | ConvertTo-Json -Depth 20 | Set-Content event.shared.json -Encoding utf8
```

Four agents requesting 1 GiB VRAM each can share a 6 GiB GPU under that policy.
The four-agent cap applies across all parallel games. CPU/RAM budgets still
apply; reduce the ML fixture's declared RAM only after profiling and rebuild
the image to update its labels. GPU sharing has not been hardware-rehearsed.
See [GPU sharing details](docs/event-runtime.md#sharing-one-gpu-across-agents).
Changing this policy requires a fresh host ledger and new event output.

The future event command is `uv run --locked python -m triad_bluff.event event.shared.json
--output event-output/shared-run-001`. It was not executed for this change.

The organizer supports native Windows and POSIX hosts using Docker Linux
containers. It uses the shared parallel Worker dispatcher from `main`. Give
every organizer process on the same host the same absolute `host.lock_dir`
to coordinate game/startup slots and CPU, RAM, scratch, and GPU leases.
For example, add `"lock_dir": "C:/bluff-runtime/host-resources"` inside `host`
on Windows, or `"lock_dir": "/var/lib/bluff-runtime/host-resources"` on Linux.

Frozen rounds record the organizer source fingerprint. After this merge or any
runtime change, use a new output directory; existing rounds from an earlier
runtime cannot be resumed with the changed source. Retain that earlier runtime
if you need to resume its rounds.

To rehearse the merged runtime with two workers and check its GPU and resume
boundaries, run from this repository:

```powershell
uv run --locked python evaluation/verify_docker.py --workers 2 --output evaluation/docker-verification-new
uv run --locked python evaluation/check_docker_edges.py --output evaluation/docker-verification-new
```

## Fresh GitHub checkout

The image digests in `event.local.json` and `event.shared.json` are frozen local
verification snapshots created before the current 1 GiB RAM/VRAM, 1 GiB scratch
and 60-second startup caps. Their labels exceed current policy; regenerate the
manifest and rebuild images before using either configuration for a new event. On a new
checkout, build local images first; the cached localhost digests belong to the
original laptop and cannot be pulled from an external registry. In PowerShell:

```powershell
git clone --branch event-runtime-docker-standardization-prism https://github.com/PRISM-TT/Bluff.git bluff-event
Set-Location bluff-event
git clone --branch event-runtime-docker-standardization-prism https://github.com/PRISM-TT/bluffEngine.git bluffEngine
git clone --branch event-runtime-docker-standardization-prism https://github.com/PRISM-TT/bluffSDK.git bluffSDK
$env:PATH = "$env:LOCALAPPDATA\Programs\DockerDesktop\resources\bin;" + $env:PATH
$env:PYTHONPATH = "$PWD\src"
docker desktop start
uv run --locked python evaluation/verify_docker.py --output evaluation/docker-verification
$config = Get-Content evaluation/docker-verification/event.json -Raw | ConvertFrom-Json
$config.appearances = 100
$config | ConvertTo-Json -Depth 20 | Set-Content event.local.json -Encoding utf8
uv run --locked python -m triad_bluff.event event.local.json --output event-output/run-001
```

The verification helper requires an NVIDIA CUDA GPU and enough RAM for this
roster. It detects the exposed GPU identifier/capacity for the generated manifest.
For CPU-only events use compliant CPU submissions and an empty `host.gpu_devices`
map. The own/baseline/ML source folders and guides are part of this repository;
SDK and benchmark are independent companion repositories, ignored when nested.
Existing sibling companion checkouts are also supported by the build/check tools.

The remaining commands below use this computer's existing organizer checkout.

These commands are for PowerShell on this computer. Start in the repository root.
The five verified images are already installed locally; no rebuild or registry
service is needed to run them. `event.local.json` contains their real immutable
digests and this machine's tested resource configuration. It is set to **100
appearances per agent**, four players, one deck, one concurrent game, and points
`[5,3,2,1]`: five agents produce **125 games**.

## 1. Start Docker and prepare your shell

Run these at the beginning of each new PowerShell session:

```powershell
Set-Location 'C:\Users\Kishlaya\Desktop\PRISM\TECH TATVA\BLUFF\Bluff'
$env:PATH = "$env:LOCALAPPDATA\Programs\DockerDesktop\resources\bin;" + $env:PATH
$env:PYTHONPATH = "$PWD\src"
docker desktop start
docker info --format 'OS={{.OSType}} CPUs={{.NCPU}} RAM-bytes={{.MemTotal}}'
```

Wait for Docker to report `OS=linux`. If the daemon is not ready, wait briefly
and repeat `docker info`. Python is already installed on this system.

## 2. Run 100 appearances per agent

```powershell
uv run --locked python -m triad_bluff.event event.local.json --output event-output/run-001
```

This runs only the agents listed in `teams`, against one another. Tables,
opponents and seats are randomized subject to exact appearance and seat quotas.
Each game uses private randomized dealing. Your agent is included here because
it is explicitly in the test roster; an actual competition roster can replace
all five entries with participant images.

The command prints accepted-game progress and final standings. The ML image
uses the RTX 4050 through the official GPU allocation; CPU images receive no GPU.

## 3. Change configuration

Edit the JSON directly:

```powershell
notepad event.local.json
```

Or update fields from PowerShell:

```powershell
$config = Get-Content event.local.json -Raw | ConvertFrom-Json
$config.appearances = 100
$config.workers = 1
$config.game.players = 4
$config.game.decks = 2
$config.game.max_turns = 1000
$config.game.position_points = @(10, 6, 3, 0)
$config.agent_policy.startup_seconds = 60
$config.agent_policy.decision_seconds = 5
$config.runtime.match_timeout = 600
$config | ConvertTo-Json -Depth 20 | Set-Content event.local.json -Encoding utf8
```

Use PowerShell 7 (`pwsh`, as on this computer) for this write command. If using
Windows PowerShell 5.1, write without a UTF-8 BOM instead:

```powershell
$json = $config | ConvertTo-Json -Depth 20
[System.IO.File]::WriteAllText((Join-Path $PWD 'event.local.json'), $json, [System.Text.UTF8Encoding]::new($false))
```

After changing configuration, start a **new output directory**:

```powershell
uv run --locked python -m triad_bluff.event event.local.json --output event-output/run-002
```

For a new randomized round without changing configuration, also use a new output
directory. You can generate a unique name automatically:

```powershell
$runDir = 'event-output/run-' + (Get-Date -Format 'yyyyMMdd-HHmmss')
uv run --locked python -m triad_bluff.event event.local.json --output $runDir
```

### Configuration reference

| Field | Meaning / constraints |
|---|---|
| `appearances` | Games **per team**, not total games. Positive integer. |
| `workers` | Maximum concurrent games, integer 1–64. Start with 1 on this laptop. Resource admission can reduce actual concurrency. |
| `game.players` | Distinct teams per game, integer 4–8. Roster must have at least this many teams. Current five-image roster supports 4 or 5 players. |
| `game.decks` | Number of 52-card decks, integer 1–8. |
| `game.max_turns` | Placement-turn cap, integer 1–10,000. A turn includes its challenge resolution; this is not a wall-clock timeout. |
| `game.position_points` | One finite, nonnegative, non-increasing reward per finishing position; length must equal players. Example four-player `[5,3,2,1]`; five-player `[7,5,3,1,0]`. |
| `agent_policy.cpu` | Maximum CPU request allowed per image. |
| `agent_policy.ram_bytes` | Maximum RAM request allowed per image. |
| `agent_policy.scratch_bytes` | Maximum temporary-storage request allowed per image. |
| `agent_policy.gpu_bytes` | Maximum declared GPU-memory requirement allowed per image; 0 excludes GPU images. |
| `agent_policy.max_processes` | Per-container process/thread limit. Current setting 128. |
| `agent_policy.startup_seconds` | Deadline for initialization/preflight startup. The participant rulebook sets this to 60 seconds. |
| `agent_policy.decision_seconds` | Deadline for one act request, including writing and receiving the response. Current 5 seconds. |
| `host.cpu` | Total CPU budget available to all active agents. |
| `host.ram_bytes` | Aggregate agent RAM budget, after reserving memory for the host/engine/Docker. |
| `host.scratch_bytes` | Aggregate temporary-storage budget. |
| `host.gpu_devices` | Map of verified physical GPU/MIG UUIDs to capacity in bytes. Current file identifies this laptop's RTX 4050. |
| `host.gpu_mode` | `exclusive` (default) or `shared` for multiple GPU agents on one device. |
| `host.gpu_max_agents_per_device` | Global concurrent agent cap per device in shared mode; default 4. |
| `host.gpu_memory_fraction` | Fraction of physical VRAM admitted in shared mode; default 0.8. |
| `runtime.max_restarts` | Nonnegative restart allowance per seat per game; exhausted allowance leaves that seat on legal fallback actions. |
| `runtime.match_timeout` | Seconds allowed for agent execution in a match. Afterward the engine completes remaining decisions with fallbacks and cleans up. |
| `runtime.stdout_limit` | Total stdout bytes allowed per container attempt. Individual protocol lines are separately limited to 4 MiB. |
| `teams` | Array of unique team names and immutable `repository@sha256:...` image references. |
| `schedule_seed` | Optional private unsigned 256-bit rehearsal seed. Omit for fresh OS randomness. Never share the private output plan with participants. |

Total games = `number_of_teams * appearances / players`. The numerator must be
divisible by players; otherwise exact appearance quotas are impossible.

Examples:

- Five teams, 4 players, 100 appearances: 125 games.
- Five teams, 4 players, 1,000 appearances: 1,250 games.
- 100 teams, 4 players, 100 appearances: 2,500 games.
- 100 teams, 8 players, 100 appearances: 1,250 games; requires suitable host resources.

For five players with the current images:

```powershell
$config = Get-Content event.local.json -Raw | ConvertFrom-Json
$config.game.players = 5
$config.game.position_points = @(7, 5, 3, 1, 0)
$config.host.cpu = 5
$config | ConvertTo-Json -Depth 20 | Set-Content event.local.json -Encoding utf8
uv run --locked python -m triad_bluff.event event.local.json --output event-output/five-player-001
```

All current images request one CPU each, so five players need a host CPU budget
of at least five. The host budget must fit all image requests; each image is capped at 1 GiB RAM
by the participant rulebook. Eight-player preflight was verified, but running eight-player tables needs at least eight
actual roster entries and a host budget that fits each possible table.

`agent_policy` values are **ceilings**, not overrides of image requests. CPU/RAM/
scratch/GPU requirements come from image labels, and actual containers receive
their declared limits. Raising a policy ceiling does not increase an image's
allocation. To change its request, rebuild the image with updated labels and
use its new immutable digest in a fresh event.

The original `event.local.json` reserves GPU devices exclusively. In that mode,
two GPU agents in a table need two devices, and games requiring this laptop's
single GPU wait for it. `event.shared.json` instead admits concurrent agents
by declared VRAM and agent slots. This is scheduling admission, not a hard
hardware VRAM quota. See the sharing configuration at the beginning of this guide.

## 4. Read results

```powershell
Get-Content event-output/run-001/standings.json -Raw | ConvertFrom-Json | Format-Table rank, team, games, wins, total_points, mean_points, fallbacks
```

Inspect faults across completed games:

```powershell
Get-ChildItem event-output/run-001/results -Filter '*.json' | ForEach-Object {
    $result = Get-Content $_.FullName -Raw | ConvertFrom-Json
    [pscustomobject]@{Game=$result.game; Turns=$result.turns; Faults=$result.faults.Count}
} | Format-Table
```

The runtime writes:

- `standings.json`: leaderboard, updated after each accepted game.
- `results/*.json`: scores, faults, fallback counts, latencies and image identities.
- `private-plan.json`: frozen schedule, private seeds and configuration identity.
- `traces/*.json`: complete organizer traces including private hands.

Keep the plan/traces and full output directory organizer-private. At the turn
cap, unfinished players share the remaining position rewards. Primary track
ranking uses mean points. Ties compare victories against the immediately higher-
ranked team; a tie for first compares against the teams in the next lower score
tier instead (rank 3 when exactly two teams tie for first). A
victory means earning more placement points in a scheduled game both teams
played. Remaining ties use confirmed first finishes, then alphabetical team
names, yielding unique final ranks.

## 5. Resume a stopped tournament

Repeat the **same command**, with the same configuration, images and organizer
code:

```powershell
uv run --locked python -m triad_bluff.event event.local.json --output event-output/run-001
```

Accepted games are verified and skipped. A completed round is checked and its
standings returned. Editing the configuration and reusing its existing output
directory is rejected; use a new output directory for changes.

To check the previously completed five-game verification round:

```powershell
uv run --locked python -m triad_bluff.event evaluation/docker-verification/event.json --output evaluation/docker-verification/round
```

After a crash, if `.event.lock` remains, verify the old event Python process is
stopped and its game containers have been cleaned up before removing that exact
lock. Inspect processes/containers first:

```powershell
Get-CimInstance Win32_Process -Filter "Name = 'python.exe'" | Select-Object ProcessId, CommandLine
docker ps -a --filter 'name=triad-bluff-' --format '{{.Names}}'
```

Only after confirming no previous event worker is active, remove the stale lock
for the affected output directory and repeat the original event command:

```powershell
Remove-Item -LiteralPath 'event-output/run-001/.event.lock'
```

## 6. Replace the roster with participant images

Replace `teams` in a separate event JSON with real unique team names and submitted
immutable image digests. Do not use the placeholder references in
`examples/event.json`. Example shape:

```json
"teams": [
  {"team": "team-001", "image": "registry.example/bluff/team-001@sha256:<actual-64-hex-digest>"}
]
```

The example illustrates one entry; a playable roster needs at least `players`
distinct teams. Tags such as `:latest` are not accepted by the official runner.
Pull external submissions before the event, while network access is available:

```powershell
$config = Get-Content event.local.json -Raw | ConvertFrom-Json
foreach ($team in $config.teams) {
    docker pull $team.image
    if ($LASTEXITCODE -ne 0) { throw "Image pull failed: $($team.team)" }
}
```

Do not run that pull loop on the already verified `localhost:32768` images:
their temporary registry was removed after the test. They are available locally,
and the official runner uses `--pull=never`. If those images are deleted, rebuild
with the helper below and replace the roster digests with the new ones.

The event itself inspects and preflights every image before playing games. For a
separate CPU-image check:

```powershell
$config = Get-Content event.local.json -Raw | ConvertFrom-Json
uv run --locked python -m triad_bluff.image_check $config.teams[0].image --players 4 --decks 1
```

For the current ML image:

```powershell
$config = Get-Content event.local.json -Raw | ConvertFrom-Json
$mlImage = ($config.teams | Where-Object team -eq 'ml').image
uv run --locked python -m triad_bluff.image_check $mlImage --gpu-device GPU-d769a7c3-698c-8cb8-4a66-f7dfc9c97cdf --gpu-memory 6439305216
```

## 7. Rebuild images / rerun verification

This builds all five images, trains the basic ML fixture, starts a temporary local
registry, pins the resulting digests, proves CUDA and runs a five-game smoke round:

```powershell
uv run --locked python evaluation/verify_docker.py --output evaluation/docker-verification-new
```

Use a new directory name for each new verification. The first CUDA build has
large downloads; later builds can reuse cached layers. It publishes only to its
temporary loopback registry and removes the registry/storage afterward.

Update your event roster to the newly built image digests:

```powershell
$config = Get-Content event.local.json -Raw | ConvertFrom-Json
$config.teams = @(Get-Content evaluation/docker-verification-new/images.json -Raw | ConvertFrom-Json)
$config | ConvertTo-Json -Depth 20 | Set-Content event.local.json -Encoding utf8
uv run --locked python -m triad_bluff.event event.local.json --output event-output/rebuilt-001
```

The edge-check helper targets the original verification directory:

```powershell
uv run --locked python evaluation/check_docker_edges.py
```

Run the complete runtime test suite with real Docker integration:

```powershell
$config = Get-Content event.local.json -Raw | ConvertFrom-Json
$env:BLUFF_TEST_IMAGE = ($config.teams | Where-Object team -eq 'own').image
uv run --locked python -m unittest discover -s tests -p test_runtime_unittest.py -v
```

Further details: `docs/event-runtime.md`,
`bluffSDK/docs/docker-submission.md`, and `evaluation/DOCKER_VERIFICATION.md`.


## Small parallel CUDA verification

The Windows Docker Desktop rehearsal uses 12 copies of the basic CUDA agent,
five games per team (15 games total), four players, one deck and 5/3/2/1 points.
An eight-container probe verifies CUDA coexistence and overlapping inference
requests before the scored two-worker event. The GPU remains driver scheduled.
See [the completed report](evaluation/parallel-gpu-verification/REPORT.md) and
[aggregate results](evaluation/parallel-gpu-verification/aggregate.json).

From this repository in PowerShell, with Docker Desktop running and NVIDIA GPU
support enabled:

```powershell
$env:BLUFF_LOAD_OUTPUT = Join-Path $PWD "evaluation/gpu-parallel-fresh-run"
uv run --locked python evaluation/prepare_parallel_gpu.py
uv run --locked python evaluation/run_parallel_gpu.py > evaluation/parallel-gpu-console.log 2>&1
uv run --locked python evaluation/report_parallel_gpu.py
```

Preparation requires at least eight Docker CPUs, seven GiB Docker RAM, and GPU
capacity for eight 512 MiB requests within the 80% reservation limit. It builds
from the ML Dockerfile by default (training is on CPU during the image build).
To reuse a compatible already-built CUDA image and its trained weights, set
`$env:BLUFF_CUDA_BASE_IMAGE` to that local image reference before preparation.
The new image gets the updated participant source and memory labels, is pinned
through a temporary registry, and stays cached after the registry is removed.
The temporary registry has no credentials: run preparation on a trusted local
network. Runtime participant containers remain disconnected from the network.

The independent watchdog aborts at 80 C, GPU telemetry failure or detected CUDA
errors; the heartbeat guard aborts if safety monitoring stops. The harness
requires no other `triad-bluff-` containers to be running, because emergency
cleanup targets that namespace. These Windows rehearsal guards are helpers,
not a general production health supervisor. Use a fresh output directory for
each run. Private game seeds, traces and live logs are ignored by Git.

The observed peak host RAM was 15.32 of 15.65 GiB, so keep this laptop at the
tested two-game/eight-agent capacity. The completed 15-game hardware run used
the root-level versions of these scripts; the repository copies have portable
repository paths, GPU discovery and optional cached-image preparation. Those
packaging adjustments were syntax checked without repeating GPU games.

## Fixed participant limits and source checks

Per-agent RAM and GPU VRAM are capped at 1 GiB. Complete source archives and
Docker images are capped at 1.5 GiB; existing turn limits and scoring stay unchanged.
Use the trusted organizer checker against the participant checkout:

```sh
uv run --locked python tools/check_submission_size.py --repo /path/to/participant --revision FROZEN_SHA --image REGISTRY/TEAM@sha256:DIGEST
```

Run from this organizer repository. The source check respects Git ignore rules;
tracked files always count. Fetch/materialize every frozen LFS asset before packaging.
See [resource limits](docs/resource-limits.md). Old cached images with larger resource
labels must be rebuilt before admission; historical rehearsal reports are not the
current resource policy.
