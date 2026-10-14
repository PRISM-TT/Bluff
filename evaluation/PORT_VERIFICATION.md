# Port verification

## Conflict resolution verification — 2026-10-08

Merged organizer main `b9222e2` into the submission PR and retained its parallel
Worker, host admission and persistent lease accounting. The merged code also
supports Windows using native shared/exclusive file locks and correctly parses
quoted Windows executable paths. CI now tests Windows and Linux.

- Windows Python 3.12: **52 tests passed**, including the real Docker lifecycle
  test using a rebuilt participant image. Linux Python 3.11 container: **51
  passed, 1 skipped**; the container has no nested Docker test image/socket.
- Ruff passed for all runtime, test and helper files changed by this resolution.
- Rebuilt all five Linux/amd64 images: own agent, benchmark, heuristic, random,
  and trained ML fixture. All passed lifecycle preflight for four players/one
  deck and eight players/eight decks.
- The merged event runner completed **five games**, with **four appearances
  per team**, `workers=2`, and **zero faults/fallbacks**. Physical CPU/RAM/GPU
  admission bounds actual concurrency; the one GPU remains exclusive.
- The RTX 4050 Laptop GPU ran the ML self-test and inference using
  PyTorch 2.6.0+cu124 / CUDA 12.4. The ML image rejected execution without GPU
  access. Resume preserved every accepted result byte, and no agent or temporary
  registry containers remained.

Commands from the organizer repository (after setting Docker PATH/PYTHONPATH):

```sh
uv run --locked pytest -o addopts='' -q
uv run --locked python evaluation/verify_docker.py --workers 2 --output evaluation/docker-verification-merge-final
uv run --locked python evaluation/check_docker_edges.py --output evaluation/docker-verification-merge-final
```

For the first command, set `BLUFF_TEST_IMAGE` to the rebuilt own-agent image
digest to execute the optional Docker lifecycle test. Generated artifacts remain
private and ignored. This is a functional rehearsal, not a 100-team throughput
measurement. Use a fresh output directory after organizer source changes.

## Earlier upstream port verification

The event behavior was ported onto Bluff main `0edec82` (Parallelization).
The existing bounded Worker, startup admission, host-slot locks, CLI commands,
and SQLite artifact path remain available. The event runner uses that Worker.

## Local validation

- Organizer: 50 Python tests passed, including the real Docker lifecycle test.
- SDK: 4 Python tests passed; lifecycle smoke and both contract hash checks passed.
- Benchmark: 5 Python tests passed; contract hashes and the benchmark harness passed.
- TypeScript: clean npm install/build and 2 protocol/lifecycle tests passed.
- Changed organizer runtime and verification tools passed Ruff checks. The
  historical `BluffSDK-agents/agents/bluff-agent/history/strategy.py` is
  preserved without reformatting.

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
uv run --locked python evaluation/verify_cpu.py --output evaluation/docker-verification-cpu-new
uv run --locked python tools/update_contracts.py
```

Generated reports, hands, seeds, traces and image digests stay in ignored private
verification directories. Shared resource-ledger exclusion across processes,
cleanup quarantine, restart checkpoints and startup deadlines also have regression
tests. CPU timings under emulation are not native-host capacity measurements.

At the time of that earlier port, CUDA had mocked boundary coverage but had not
been rehearsed on NVIDIA hardware. The October 8 verification above now exercises
the merged implementation on the actual Windows/NVIDIA host.
