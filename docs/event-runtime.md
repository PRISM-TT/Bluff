# Event runtime operator guide

Scope: execute frozen participant Docker images against one another. There is
no registration, upload portal, image build service, or remote-agent hosting API.
The local SDK/benchmark agents are development fixtures only.

## Configure and run

Edit examples/event.json with the real roster, immutable image digests,
appearance quota, scoring vector, event limits, and measured host capacity.
Its registry references are placeholders. Reserve capacity for the OS, engine,
Docker daemon, and scheduler; host capacity means capacity available to agents.
Pull every submitted digest before execution on a Linux/amd64 Docker host.

```powershell
$env:PYTHONPATH="Bluff/src"
uv run --locked python -m triad_bluff.event Bluff/examples/event.json --output event-output
```

Linux equivalent: `uv run --locked python -m triad_bluff.event
Bluff/examples/event.json --output event-output` (one command line).

Each roster team is included exactly appearances times. A game has game.players
distinct submitted teams; your agent is not automatically included. 100 teams
x 100 appearances / 4 players = 2,500 games. For 8 players this is 1,250 games.
The total appearance count must be divisible by player count; impossible quotas
are rejected rather than silently giving some teams fewer games. Team count
itself need not be divisible by player count.

## Scheduling and randomness

Every game gets a randomized table and randomized seats subject to exact team
and seat quotas. Quota matching gives each team floor/ceil(appearances/players)
appearances in every seat. Random tie-breaking and repeated-pair costs favor
opponent diversity. This is constrained randomized scheduling, not independent
uniform sampling: independent sampling cannot guarantee exact appearances.
Full pair coverage is measured and reported, not guaranteed for every roster.

An omitted schedule_seed uses 256-bit OS randomness. Set an explicit unsigned
256-bit seed only for private reproducible rehearsal. Each game receives a
domain-separated HMAC-SHA256 deal seed, independent of schedule RNG output.
Game/request IDs contain event IDs and game indices, never shuffle seeds.
The deck, remainder-card recipients, and starting player are shuffled using
the game's private deterministic RNG. OS randomness is used for an omitted
standalone game seed. Each deck has 52 distinct internal identities; public
rank/suit duplicates expose no deck IDs.

## Rules and scoring

players: 4–8; decks: 1–8; max_turns: 1–10,000 resolved placement turns.
All cards are dealt; random seat order distributes any remainder fairly.
Four cards maximum per batch remains unchanged. Finish after players-1
confirmed finishers and award the remaining player the last position.

position_points must contain one finite, nonnegative, non-increasing value per
position. Defaults: [5,3,2,1] for four players; [players,...,1] otherwise.
At the turn cap, confirmed finishers retain their rewards and unfinished players
split the remaining position rewards equally. Primary track ranking uses mean
points. If teams tie, compare their victories against the immediately higher-
ranked team; for a first-place tie, use the teams in the next lower score tier
instead (rank 3 when exactly two teams tie for first). A victory is
a scheduled game both teams played in which one earned more placement points.
If still tied, compare confirmed first finishes, then team names alphabetically
to assign unique ranks. Wins count confirmed first finishers; all-unfinished
draws have no fabricated winner.

## Docker and ML allocation

See ../bluffSDK/docs/docker-submission.md in the sibling SDK checkout for the participant image contract.
Images are inspected and preflighted before matches, including on resume.
The per-agent agent_policy is a ceiling; labels declare each image's request.
Each scheduled table is checked against the whole host before dispatch.
The shared ResourcePool atomically reserves CPU, RAM, scratch, and GPU
allocations across concurrent games and releases them after cleanup. Set
host.lock_dir to a shared absolute directory to extend accounting across
organizer processes. The CLI uses --host-lock-dir for the same ledger.
Concurrent dispatchers must agree on host capacity and worker count. Leases
survive crashes; after stopping dispatchers and confirming container removal,
an operator can remove stale entries from the shared leases.json ledger.
workers bounds parallel matches; admission may reduce actual concurrency.

For GPU events, set agent_policy.gpu_bytes to the allowed requirement and add
verified device capacities to host.gpu_devices, e.g.
`{"GPU-actual-uuid":17179869184}`. Configure real exclusive GPU/MIG identifiers;
do not list overlapping MIG partitions and their parent GPU together. The
operator is responsible for checking the host/device capacities and preventing
other services from using those devices. With the default `host.gpu_mode` of
`exclusive`, a table with four GPU agents needs four assignable devices.
`--gpus all` is never used.

### Sharing one GPU across agents

Set these fields in `host` to admit multiple containers on the same device,
within the same game and across parallel games:

```json
"gpu_mode": "shared",
"gpu_max_agents_per_device": 4,
"gpu_memory_fraction": 0.8
```

The byte capacities in `gpu_devices` are measured physical VRAM. Shared mode
reserves only 80% by default, leaving headroom for CUDA contexts, libraries and
other device overhead. Each image's `org.triad-bluff.gpu-bytes` label reserves
that many bytes; both total bytes and active agent count must fit. For a 6 GiB
device, four agents requesting 1 GiB each fit the default budget. The cap of four
is global across games and organizer processes, not four per worker.

Allocation is atomic for the entire table. Mixed CPU/GPU tables, multiple
devices, release of individual leases, and uncertain-cleanup quarantine remain
supported. Assignment searches feasible device combinations, including cases
where a greedy packing would incorrectly reject a table. Shared leases persist
per-device bytes and agent counts. Busy polling does not rewrite unchanged
lease journals. In shared mode, the usual randomized scheduler needs no
one-GPU-team-per-table constraint.

The CLI exposes `--gpu-mode shared --gpu-max-agents-per-device 4
--gpu-memory-fraction 0.8`. `workers` still bounds concurrent games, and each
agent's CPU/RAM/scratch request must also fit. Four images requesting 1 GiB RAM
each still require 4 GiB host RAM, independently of their GPU requirements.
Participant images may request at most 1 GiB RAM and 1 GiB temporary storage, and
startup is limited to 60 seconds. Existing cached image labels do not change
automatically; rebuild them under the current limits before using them in a new event.

Docker passes `BLUFF_GPU_MEMORY_BYTES` to GPU agents. The basic ML agent sets
PyTorch's CUDA caching-allocator fraction before loading weights onto the GPU.
Other participant frameworks must respect the declared budget using their own
allocator controls and include context/library overhead in profiling.
[PyTorch documents the allocator limit](https://docs.pytorch.org/docs/stable/generated/torch.cuda.memory.set_per_process_memory_fraction.html).

Shared access allows concurrent processes and driver scheduling. It does not
provide hardware VRAM, fault isolation, a guaranteed compute percentage, or a
hard quota on arbitrary CUDA allocations. Participant code can bypass a
framework allocator limit. For isolation between untrusted submissions, retain
exclusive GPU/MIG allocation; [NVIDIA documents these sharing limitations](https://docs.nvidia.com/datacenter/cloud-native/gpu-operator/24.9.1/gpu-sharing.html).

Changing GPU policy requires stopped dispatchers, verified container cleanup,
and a new empty shared ledger directory. The versioned host profile prevents
mixing old/exclusive and shared accounting. Use a new event output directory
after this runtime change. No GPU hardware checks or games were run when adding
this feature; verification used allocation, locking, and mocked allocator tests.

Names contain a random per-launch UUID and seat. Docker runs with stdin open,
no pull/network, read-only root, non-root UID, dropped capabilities, bounded
RAM/CPU/pids/tmpfs, and no Docker log file. Cleanup explicitly removes the
named container before releasing admission. Cleanup failures are infrastructure
failures and quarantine that match's resource reservation until operator
recovery. No host volumes or participant-provided Docker flags are accepted.

## Faults, persistence, and resume

The transport bounds line buffering and response queues before parsing. It
also bounds retained stderr and per-attempt stdout. Writing stdin and receiving
the response share a deadline. Startup failures/invalid actions get legal
fallbacks, bounded retries, and accepted checkpoint restoration. The overall
match deadline stops agents and completes remaining engine decisions through
fallbacks. Thus the deadline bounds agent execution, not subsequent engine
completion and cleanup. Bad source/process launch, Docker creation exit 125,
oversized organizer messages, and failed cleanup abort as infrastructure errors.

Protocol observations still carry full histories. Very large configured games
can exceed the 4 MiB observation contract; this aborts the attempt as an
infrastructure/configuration error instead of penalizing the team. Rehearse
the chosen decks/cap/agents and choose event parameters that fit the contract.

Output files:
- private-plan.json: frozen schedule, private seeds, schedule audit, normalized
  game configuration, input manifest hash, and organizer source fingerprint.
- results/NNNNNN.json: one atomic accepted result per scheduled game, submitted
  image IDs, faults, rewards, and organizer trace hash.
- traces/NNNNNN.json: private hands, seed, and complete accepted action trace.
- standings.json: aggregate leaderboard, updated after each accepted game.

**Keep the entire output directory organizer-private.** It contains hidden
hands/seeds. Publish only reviewed standings/public replay projections.
Atomic files and an exclusive .event.lock protect a single organizer process.
After a host crash, verify all prior workers/containers have stopped before
removing a stale lock. Run the same command to resume; accepted games are
verified against the plan and trace hashes and are not rerun. Changed manifest
or organizer source is rejected. Infrastructure failure requires operator
recovery/resume; there is no automatic score-affecting retry loop.

This is a single-host runtime, not a distributed queue. Event games run through
the same bounded Worker and startup admission used by match/evaluate. Event
result files are the acceptance journal; SQLite remains available for the
match/evaluate artifact path.
Partial standings show completed games and should not be final qualification
results until all scheduled games are accepted.

## Verification commands

```powershell
$env:PYTHONPATH="Bluff/src"
uv run --locked python -m unittest discover -s Bluff/tests -p test_runtime_unittest.py -v
uv run --locked python tools/update_contracts.py
python bluffSDK/tools/check.py
python bluffSDK/tools/check_contract.py
```

The unittest suite includes actual local subprocess hostility/lifecycle checks,
engine dimensions/scoring, 100-team scheduling, resource reservations, mocked
Docker inspect/arguments/cleanup, preflight, and resumable event orchestration.
A real Docker host is required for image_check and actual event rehearsal.
Optional integration: set BLUFF_TEST_IMAGE to a locally available compliant
CPU image digest before running the suite. Without it that integration is skipped.

## Validation of this port

Run the Python suites in all three repositories, SDK contract/smoke checks,
and `npm ci && npm test` in `bluffSDK/templates/typescript`. CI includes these
checks. The original Windows/CUDA report is historical evidence for the older
PR; it does not certify this port. POSIX is required for organizer file locks.

`uv run --locked python evaluation/verify_cpu.py --output evaluation/docker-verification-cpu-new`
builds six CPU participants, preflights four-player/one-deck and eight-player/
eight-deck lifecycle requests, runs six parallel scheduled games, verifies
resume preserves accepted bytes, and checks container cleanup. Images go only
to a temporary loopback registry. Keep its generated outputs private.

## Fixed event ceilings

Per-agent RAM and VRAM requirements cannot exceed 1 GiB. Source archives and
participant code/assets must fit 1.5 GiB. Set the top-level `approved_bases` list
to immutable organizer dependency-base digests to exclude verified base layers
from image accounting. All added layers count; without approved bases, the full
image must fit 1.5 GiB. See [shared-base setup](../deploy/shared-base/README.md) and
[resource limits](resource-limits.md).
