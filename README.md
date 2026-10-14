# Bluff — evaluator and authoritative game engine

This repository contains the trusted Triad Bluff v1 rules engine, protocol
helpers, local simulator, schedule/scoring utilities, replay projections, and
the process runner used by evaluation. The engine is standard-library-only;
FastAPI is optional.

```bash
uv sync --locked --extra dev
uv run --locked pytest
uv run --locked python -m triad_bluff.cli simulate --seed 7
```

The engine is authoritative. Participant programs receive only the observation
returned by `observe(state, seat)` and submit structured semantic actions. Full
card identities and sealed challenge choices remain in organizer state.

See `docs/rulebook.md` for the player-facing guide, and `docs/ruleset.md` and
`docs/protocol.md` for the engine rules and protocol. The participant starter
is in `../bluffSDK`, participant fixtures are in `../BluffSDK-agents`, and the
private benchmark agent is in `../bluffEngine`.

## Parallel games

Run independent protocol matches through a bounded thread pool:

```bash
uv run --locked python -m triad_bluff.cli match --backend local --trusted-development \
  --cmd "python3 /path/to/agent.py" --games 10000 --concurrency 2
```

One `--cmd` runs that program in every configured seat; repeat it once per seat
to provide different programs. Each game starts its own agent processes. For
official Docker matches use `--backend docker` (the default) and one image or one per seat
using immutable image digests. GPU images need `--gpu` and measured
`--gpu-device ID=GIB` allocations. Devices are exclusive by default;
`--gpu-mode shared` enables concurrent agents with per-device byte/slot admission.
See [GPU sharing](docs/event-runtime.md#sharing-one-gpu-across-agents).

For a team tournament, create an organizer-only `entries.json` mapping team IDs
to frozen Docker images, or to argv arrays for trusted local development:

```json
{"a": "registry/agent-a@sha256:...", "b": "registry/agent-b@sha256:...",
 "c": "registry/agent-c@sha256:...", "d": "registry/agent-d@sha256:..."}
```

```bash
uv run --locked python -m triad_bluff.cli evaluate --entries entries.json \
  --appearances 1000 --concurrency 2 --artifacts data/final
```

With 40 entries this runs 10,000 scheduled games. Team count need not be a
multiple of the player count; total appearances must be divisible by it. Each
team receives its exact appearance quota and balanced seat exposure. See
[evaluation execution](docs/evaluation.md) for resource budgets and persistence.

Baseline simulation also accepts `simulate --games 10000 --concurrency 2`.
Those simulations share the Python interpreter; separate agent processes in
protocol matches provide CPU parallelism.

## Configurable Docker events

`simulate`, `match`, and `evaluate` accept `--players 4..8`, `--decks 1..8`,
and `--points` with one reward per finishing position. Four cards per batch
remains the limit. Existing `--games`, `--concurrency`, and artifact persistence
are preserved.

For an official resumable tournament, edit the roster and host capacity in
[examples/event.json](examples/event.json), pull the submitted image digests,
and run:

```bash
uv run --locked python -m triad_bluff.cli event examples/event.json --output event-output
```

The event command uses the same bounded Worker and startup admission as
`match` and `evaluate`. It inspects and preflights every image, reserves each
table's declared resources, and persists a frozen schedule and accepted results.
Set `host.lock_dir` to one common absolute directory for every dispatcher on
that host; `match`/`evaluate` use the same directory via `--host-lock-dir`.
Private outputs contain hidden hands and seeds. See the
[event runtime guide](docs/event-runtime.md) for image contracts, resume,
cleanup recovery, and hardware verification.

The SDK, agent fixtures, and benchmark stay in the sibling `../bluffSDK`,
`../BluffSDK-agents`, and `../bluffEngine` repositories.
`tools/update_contracts.py` regenerates their contract copies, writing LF bytes
before recording hashes. Run it from this checkout after editing the organizer
contract.

CPU Docker rehearsal (six participants, parallel games and resume):

```bash
uv run --locked python evaluation/verify_cpu.py --output evaluation/docker-verification-cpu-new
```

This uses a temporary loopback registry and publishes no images externally.
The CUDA fixture and `evaluation/verify_docker.py` require a Linux/NVIDIA host.

## Participant resource limits

RAM is limited to **1 GiB**, GPU VRAM to **1 GiB**, and participant code/assets to
**1.5 GiB**. Organizer-approved dependency bases can be excluded from image
accounting; see [resource limits](docs/resource-limits.md). Existing turn-limit
scoring and timing rules remain unchanged.
See [resource limits and the Git-aware size checker](docs/resource-limits.md).
