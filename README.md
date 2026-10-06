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

The event runtime supports 4–8 players, 1–8 decks, configurable position points,
exact randomized appearance quotas, and immutable participant Docker images.
Start with [the event operator guide](docs/event-runtime.md) and
[the participant image contract](../bluffSDK/docs/docker-submission.md).
`python -m triad_bluff.event manifest.json --output event-output` runs/resumes
an event on a prepared Docker host; there is no registration or web portal.

This branch also includes [copy-paste operator commands](RUNNING.md), the
configured local roster (`event.local.json`), Docker verification/build helpers
under `evaluation/`, and own/heuristic/random/basic-CUDA submission source folders.
See the fresh-checkout section in RUNNING.md before using the laptop-specific
cached image digests on a new machine. Benchmark and SDK remain separate
repositories; helpers support both nested and sibling companion checkouts.
