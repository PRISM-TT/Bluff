# Port verification

The event behavior was ported onto Bluff main `0edec82` (Parallelization).
The existing bounded Worker, startup admission, host-slot locks, CLI commands,
and SQLite artifact path remain available. The event runner uses that Worker.

## Local validation

- Organizer: 50 Python tests passed, including the real Docker lifecycle test.
- SDK: 4 Python tests passed; lifecycle smoke and both contract hash checks passed.
- Benchmark: 5 Python tests passed; contract hashes and the benchmark harness passed.
- TypeScript: clean npm install/build and 2 protocol/lifecycle tests passed.
- Changed organizer runtime and verification tools passed Ruff checks. The
  historical `evaluation/before/strategy.py` is preserved without reformatting.

## Real Docker CPU rehearsal

`evaluation/verify_cpu.py` built Linux/amd64 images for the SDK starter,
benchmark, bundled agent, heuristic, random and TypeScript participants.
The host was Docker Desktop on an ARM Mac, using amd64 emulation.

All six images passed initialize/place/challenge/game_over/done preflight for
four-player/one-deck and eight-player/eight-deck configurations. A six-game
four-player tournament used two workers and gave each participant exactly four
appearances, with zero faults or fallbacks. Resume preserved all accepted result
bytes. An additional eight-player/eight-deck match completed its 20-turn cap
with zero faults or fallbacks. No agent or temporary registry containers remained.

Commands:

```sh
python evaluation/verify_cpu.py --output evaluation/docker-verification-cpu-new
python tools/update_contracts.py
```

Generated reports, hands, seeds, traces and image digests stay in ignored private
verification directories. Shared resource-ledger exclusion across processes,
cleanup quarantine, restart checkpoints and startup deadlines also have regression
tests. CPU timings under emulation are not native-host capacity measurements.

The CUDA fixture is included with exclusive GPU allocation and mocked boundary
coverage. This port has not been rehearsed on NVIDIA hardware. The original
Windows/CUDA report describes the earlier PR, not the current implementation.
