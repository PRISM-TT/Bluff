# Bluff — evaluator and authoritative game engine

This repository contains the trusted Triad Bluff v1 rules engine, protocol
helpers, local simulator, schedule/scoring utilities, replay projections, and
the process runner used by evaluation. The engine is standard-library-only;
FastAPI is optional.

```bash
python -m venv .venv
.venv/bin/pip install -e '.[dev]'
PYTHONPATH=src python -m pytest
PYTHONPATH=src python -m triad_bluff.cli simulate --seed 7
```

The engine is authoritative. Participant programs receive only the observation
returned by `observe(state, seat)` and submit structured semantic actions. Full
card identities and sealed challenge choices remain in organizer state.

See `docs/ruleset.md` and `docs/protocol.md` for the frozen-in-code draft
variant. The participant starter is in `../bluffSDK`; the private benchmark
agent is in `../bluffEngine`.

## Parallel games

Run independent protocol matches through a bounded thread pool:

```bash
PYTHONPATH=src python -m triad_bluff.cli match --backend local --trusted-development \
  --cmd "python3 /path/to/agent.py" --games 10000 --concurrency 2
```

One `--cmd` runs that program in all four seats; repeat it four times to provide
different seat programs. Each game starts its own four agent processes. For
official Docker matches use `--backend docker` (the default) and one or four
`--image` values containing frozen image references. Add `--gpu` for GPU games.

For a team tournament, create an organizer-only `entries.json` mapping team IDs
to frozen Docker images, or to argv arrays for trusted local development:

```json
{"a": "registry/agent-a@sha256:...", "b": "registry/agent-b@sha256:...",
 "c": "registry/agent-c@sha256:...", "d": "registry/agent-d@sha256:..."}
```

```bash
PYTHONPATH=src python -m triad_bluff.cli evaluate --entries entries.json \
  --appearances 1000 --concurrency 2 --artifacts data/final
```

With 40 entries this runs 10,000 scheduled games. The existing scheduler requires
a multiple of four teams and appearances in multiples of four. See
[evaluation execution](docs/evaluation.md) for resource budgets and persistence.

Baseline simulation also accepts `simulate --games 10000 --concurrency 2`.
Those simulations share the Python interpreter; separate agent processes in
protocol matches provide CPU parallelism.
