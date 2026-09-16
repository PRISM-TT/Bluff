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
