# Event runtime changes

## Parallel runtime merge — 2026-10-08

- Merged the current organizer `main` (b9222e2) into the PR branch. Kept its
  shared Worker dispatcher, bounded parallel scheduling, startup admission,
  persistent resource leases and quarantine, protocol validation, and frozen
  result/trace verification. The earlier implementation notes below describe
  the original October 6 work; this merge supersedes overlapping internals.
- Added `src/triad_bluff/file_locks.py`: POSIX retains flock; Windows uses
  LockFileEx/UnlockFileEx for shared profiles and exclusive match/resource locks.
  `host_slots.py` and `resources.py` now import this portable adapter.
- Fixed local CLI parsing of quoted Windows executable paths and added real
  subprocess coverage. Added cross-process lock exclusion/release tests, and
  made the mocked event test independent of an installed Docker executable.
- Kept LF schema bytes consistent with published contract hashes. Added Windows
  alongside Linux to the GitHub Actions test matrix.
- Added `--workers` to the CUDA verification helper and `--output` to its edge
  checks, so parallel rehearsals can use a fresh artifact directory.
- Retained the configuration guide, implementation plan, and laptop manifest.
  Updated the guide to explain compatibility and shared host allocation.
- Verification results are recorded in `evaluation/PORT_VERIFICATION.md`.

## Original event runtime changes — 2026-10-06

Implemented the plan in IMPLEMENTATION_PLAN.md. Scope is organizer-side
execution of submitted images against one another; no registration/portal
features were added. The supported event entrypoint is triad_bluff.event,
not the four-agent development benchmark run_matches.py.

## Rules and configuration

- Bluff/src/triad_bluff/engine.py: validated per-game players (4–8), decks (1–8),
  position_points, and placement cap; defaults retain 4 players, 1 deck, rewards
  5/3/2/1. Dynamic hands, histories, active seats, challenge priority, finishing,
  observations, and scoring. Config is published to agents. Remainder-card
  recipients and starting player are randomized; missing seed uses OS randomness.
- cards.py: unique internal physical identities across multiple decks;
  rank/suit faces remain public and deck IDs remain private.
- scoring.py: configurable reward vector and preserved partial-tie allocation.
- simulator.py: configured agent count and dynamic fallback accounting.
- baselines.py: impossibility checks use four rank copies per configured deck.
- cli.py: --players, --decks, --points for development simulations.
- replay.py: traces record the complete public game configuration.

## Scheduling and event execution

- scheduler.py: replaced cyclic quartet partitions with randomized quota
  matching. Exact appearance quotas, floor/ceil seat quotas, distinct players,
  repeat-pair minimization with random tie-breaking, feasibility validation,
  reproducibility, and actual opponent/pair exposure audits. Deal seeds use
  domain-separated HMAC-SHA256; default scheduling seed uses 256-bit OS randomness.
- event.py (new): participant-only image roster, 100 appearances by default,
  image inspection and lifecycle preflight, frozen private plan, bounded thread
  pool, host reservations, atomic per-game accepted results and private traces,
  image identity and trace hashes, shared-rank standings, confirmed wins,
  latency/fault records, config/source freeze, exclusive output-directory lock,
  and resume without rerunning accepted games. Infrastructure failures require
  operator recovery; no silent score-affecting automatic retry loop.
- image_check.py (new): inspect and preflight an immutable submitted image on
  a Docker host before the event, including optional exclusive GPU allocation.
- examples/event.json (new): configurable operator manifest with placeholder
  digests, CPU policy, host capacity, workers, scoring, and runtime budgets.

## Docker and ML standard

- submissions.py: immutable SHA-256 image references; image label/ENTRYPOINT/
  Linux-amd64/non-root validation; per-image requests bounded by event policy;
  unique UUID-based container names; stdin forwarding; pull disabled; fixed
  security flags and UID; bounded tmpfs/CPU/RAM/pids; writable /tmp cache paths;
  no Docker disk logging; assigned GPU/MIG identifier instead of --gpus all.
  Image-provided NVIDIA visibility is overridden for CPU and GPU allocations.
  Unknown backends are rejected rather than bypassing trusted-local checks.
- resources.py: finite validated per-agent limits; atomic shared CPU/RAM/
  scratch accounting and exclusive configured GPU/MIG capacity allocation.
  GPU capacity is admission accounting, not a software VRAM quota. Existing
  HostAdmission remains for compatibility but is not the event allocator.
- match_worker.py: dynamic seat validation, prepared image submissions,
  shared ResourcePool enforcement, bounded allocation waits, per-seat Docker
  resources, and reservation release after cleanup. Failed container removal
  quarantines the lease rather than making uncertain capacity available again.
- Standardized bluffSDK/Dockerfile, Dockerfile.cpu, Dockerfile.gpu,
  bluff-agent/Dockerfile, bluffEngine/Dockerfile, and the TypeScript Dockerfile:
  resource labels, exec-form entrypoint, USER 10000:10000. Python templates copy
  requirements/src/models/submission.json and install declared dependencies at
  build time. GPU template provides packaging structure, not model weights.
- Added .dockerignore and models/README.md in SDK/agent/benchmark directories.
  These models directories contain documentation, not trained weights.

## Fault handling and bounded transport

- local_runner.py: binary UTF-8 transport; bounded stdout line buffer and
  two-item response queue; per-attempt stdout budget; bounded retained stderr;
  writes and reads share request deadlines. Startup/response/action faults get
  legal fallbacks. Restarts are bounded and retain the last accepted checkpoint.
  Deadlines include a match-wide agent-execution budget; expired matches finish
  through deterministic fallback decisions. Terminal acknowledgements are
  checked. Containers are explicitly removed; process cleanup is bounded.
  Organizer serialization/launch, Docker create exit 125, and cleanup failures
  are infrastructure errors rather than scored agent faults.
- Full histories are still sent. An oversized organizer message aborts safely
  as a configuration/infrastructure error; event hosts must rehearse large
  deck/cap configurations against the published 4 MiB observation limit.
- run_matches.py: development harness uses opaque game IDs, sends public
  configuration, uses deadline-aware requests, and no longer fabricates wins
  through alphabetical tie-breaking. It remains a four-agent trusted local
  benchmark, with its own legacy orchestration; use event.py for official play.

## SDK and example alignment

- Bluff protocol.py: additive initialization configuration, dynamic seats,
  finite checkpoint validation, and bounded parsing error handling.
- Organizer initialize/observation/outcome schemas: configurable seats and
  hand sizes; configuration schema for players/decks/cap/reward vector.
- tools/update_contracts.py (new): regenerates independent SDK Python protocol
  copies, organizer JSON schemas, TypeScript schema copies, and VENDOR hashes
  from the current local authoritative contract (revision event-runtime-v2).
- Regenerated protocol.py, schemas/*.json, VENDOR.json, schemas/VENDOR.json
  under bluffSDK/src/bluff_agent, bluff-agent/src/bluff_agent, and
  bluffEngine/src/bluff_benchmark; TypeScript schemas and VENDOR.json likewise.
  The benchmark now uses the SDK lifecycle adapter and strict valid headers.
- Updated SDK default strategies and heuristic/truthful examples, participant
  strategy.py, and benchmark knowledge.py for multi-deck impossibility checks.
  Participant opponent profiles now cover all configured seats.
- TypeScript protocol.ts: version/header/config checks, dynamic player/deck
  initialization, fresh game state, input and checkpoint size checks.
- Updated benchmark lifecycle and scheduler/submission tests for the contract.

## Documentation

- IMPLEMENTATION_PLAN.md: initial implementation sequence and scope.
- Bluff/docs/event-runtime.md: commands, configuration, schedule semantics,
  scoring, GPU admission assumptions, fault policy, private artifacts, resume,
  single-host boundaries, and verification instructions.
- bluffSDK/docs/docker-submission.md: mandatory participant image contract,
  labels, dependencies/weights, CPU/GPU templates, build/push/digest commands,
  preflight, public game config, output budgets, and fallback behavior.
- Updated Bluff/README.md, bluffSDK/README.md, SDK submission/protocol/
  rules-evaluation docs, organizer ruleset/evaluation docs, and participant
  README to point to the supported runtime and current contract.

## Verification and compatibility

Final run: 22 unittest cases, 21 passed, 1 Docker integration skipped, in
22.491 seconds. Final schedule audit saved in
evaluation/event_schedule_audit.json: 2,500 games, 100 appearances and 25
appearances per seat per team, all 4,950 opponent pairs covered, 99 unique
opponents per team, maximum repeated pair count four (private seed 42 rehearsal).

- Dependency-free unittest suite in Bluff/tests/test_runtime_unittest.py
  covers existing engine/protocol/scheduler assertions plus all player counts,
  1/2/8 decks, configurable rewards, partial ties, 100-team schedules, seat
  quotas, resource/GPU exclusion, image labels/names/digests, blocked stdin,
  stdout floods, crashes, deadlines, checkpoint restoration, cleanup/quarantine,
  actual SDK subprocess matches/preflight, and event persistence/resume.
- Python SDK lifecycle and contract hashes passed; benchmark lifecycle and
  strategy checks passed. TypeScript contract hashes and source lifecycle
  passed using Node 24 type stripping; tsc/compiler build was not available.
- Five development mixed-agent games completed with zero faults/fallbacks.
- An eight-player/two-deck CLI simulation with custom rewards completed with
  zero fallbacks. Event/image-check CLI entrypoints load successfully.
- Docker CLI is not installed on this machine. Docker inspection/cleanup and
  event orchestration are tested with mocks; actual transport uses real local
  subprocesses. Real container/GPU execution is not certified here. Optional
  real Docker integration is skipped unless Docker and BLUFF_TEST_IMAGE exist.
- pytest is not installed. The provided stdlib unittest suite also invokes
  the existing dependency-free engine/protocol/scheduler tests directly.
- Legacy default fixtures remain supported under protocol 1.0; configurable
  official images must declare runtime=2 and use updated SDK contracts.
  Seeded deals change because dealing/remainder handling changed: historical
  benchmark JSON files are preserved but are not a new-engine comparison.

## 2026-10-06: Real Docker and CUDA verification

- Installed the signed official Docker Desktop per user, using WSL 2. The Linux
  engine starts successfully without reboot: Docker Engine/CLI 29.8.2, kernel
  6.6.87.2-microsoft-standard-WSL2, 12 CPUs, 8,140,308,480 bytes engine RAM.
  Docker exposes the NVIDIA RTX 4050 Laptop GPU with 6,141 MiB device memory.
  Installation is recorded in evaluation/install_docker.ps1.
- Added build arguments for RAM/scratch labels in the existing own and benchmark
  Dockerfiles. Defaults remain 4 GiB/1 GiB; the laptop smoke images declare
  256 MiB/64 MiB and use the runtime's matching enforced limits.
- Added bluff-baselines: independent SDK-only heuristic/random containers with
  checkpointed private RNG. Added bluff-ml-agent: CPU build-time synthetic
  training, packaged weights, pinned PyTorch 2.6.0 CUDA 12.4, mandatory CUDA
  self-test, actual GPU inference on every decision, and diagnostic checkpoints.
  The ML fixture requests 2 GiB RAM, 128 MiB scratch and a GPU with >=1 GiB memory.
- Extended tools/update_contracts.py to maintain the two new vendored SDK copies
  and their schema/protocol provenance. Participant images import no organizer
  engine internals. Added READMEs describing model purpose and resource requests.
- Preflight now returns accepted checkpoint evidence and propagates the accepted
  challenge checkpoint through lifecycle completion.
- Fixed a real Docker --rm / explicit removal race: retry only an in-progress
  removal, bounded by the existing total 10-second deadline. Resource release
  requires success or confirmed absence; other errors still quarantine leases.
  Added regression cases for convergence and expired cleanup deadline. Actual
  Docker lifecycle and cleanup/quarantine tests pass.
- Added evaluation/verify_docker.py: local loopback registry, immutable image
  digests, build logs, physical GPU inventory, full SDK preflight proof, packaged
  training metrics, a five-game randomized four-player event with four appearances
  per agent, and assertions requiring zero faults/fallbacks. The temporary
  registry is removed; built images remain local. Frozen rounds cannot be replaced
  accidentally; use --output for a new verification directory.
- Added evaluation/check_docker_edges.py for maximum player/deck lifecycle,
  missing-GPU rejection, accepted-result resume integrity and container cleanup.
  See evaluation/DOCKER_VERIFICATION.md for reproduction and artifacts. The earlier
  section's missing-Docker limitation describes the state before this installation.
- Real verification completed: five games, four appearances per participant,
  zero faults/fallbacks. Own scored 16 points (2 wins), ML 13 (1), benchmark 11
  (1), heuristic 11 (1), random 4 (0). CUDA checkpoint evidence confirms RTX 4050,
  PyTorch 2.6.0+cu124, CUDA 12.4, GPU self-test and actual network inference.
  All 22 runtime tests pass with no skips. All five images pass maximum
  eight-player/eight-deck preflight; GPU absence is rejected; event resume preserves
  accepted results exactly; no agent containers remain. Removed the temporary
  registry and its verified anonymous volume; helper now also automatically
  removes that volume on future runs. Built participant images remain local.

## 2026-10-06: Operator commands and editable local configuration

- Added RUNNING.md with copy-paste PowerShell startup, configuration editing,
  fresh tournament/resume commands, leaderboard/fault inspection, quota/scoring
  constraints, resource/GPU allocation explanations, roster intake, image checks,
  rebuilds and tests. Documents the distinction between per-team appearances and
  total games, frozen event identity, and the removed temporary local registry.
- Added event.local.json using the five real locally available image digests and
  tested laptop resource settings, with 100 appearances per agent (125 games).
  This is a new editable configuration; the accepted verification round and its
  configuration were preserved. No new tournament was launched for documentation.

## 2026-10-06: GitHub branch packaging

- Included the root-level operator guides, local manifest, implementation history,
  source/build/check helpers, own agent, baseline agents and CUDA fixture inside
  the organizer repository as requested. Kept private plans/traces/build artifacts
  outside version control. Added ignore rules for event outputs and independently
  cloned SDK/benchmark companions.
- Adapted published helpers and regression tests to organizer-root checkouts with
  nested or sibling companion repositories. Added fresh-clone/build instructions
  and corrected the published guide's repository-relative commands. Docker helpers
  also accept an existing Docker CLI on Linux without Windows LOCALAPPDATA.
- Created matching event-runtime-docker-standardization branches in the organizer,
  benchmark and SDK repositories. Existing local main commits are the branch bases;
  the organizer remote contains a newer parallelization commit, which has not been
  merged into this separately tested implementation.
- Added LF checkout attributes in all three repositories so the vendored
  protocol/schema content hashes remain valid on Windows and Linux checkouts.
  Included the historical strategy source needed by check_agent.py, while
  ignoring generated comparison reports and organizer-private event artifacts.

## 2026-10-06: Separate PRISM-TT branches

- Prepared event-runtime-docker-standardization-prism in each of the three
  original repositories. Organizer branch contains runtime/agents/scripts/docs;
  SDK and benchmark source remain in their respective repositories. Preserved
  the previously pushed consolidated personal-repository branch.
- Updated fresh-clone commands for the matching PRISM-TT branch names. Companion
  lookup now verifies actual entrypoint files so leftover ignored cache directories
  from switching layouts do not mask valid sibling repository checkouts.
