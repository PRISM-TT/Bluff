# Evaluation boundary

For runtime 2, official Docker execution requires inspected immutable image
digests and a shared host ResourcePool. Use [the event runtime](event-runtime.md)
for the supported entrypoint; the legacy examples below describe the original
four-player interface and are not complete event launch commands.

Local subprocess execution is available only for trusted development:

```python
run_match(commands, seed=1, backend="local", trusted_development=True)
```

Official evaluation uses immutable image digests and Docker:

```python
from triad_bluff.resources import ResourcePool

pool = ResourcePool(cpu=8, ram_bytes=32 * 1024**3, scratch_bytes=8 * 1024**3)
# Supply real 64-character digests for every configured seat.
run_docker_match(images, seed=1, resource_pool=pool)
```

The Docker argv disables networking, uses a read-only root, drops capabilities,
sets `no-new-privileges`, runs as a non-root UID, applies CPU/RAM/process/tmpfs
limits, and uses `--rm`. GPU memory accounting is admission accounting, not a
hardware VRAM partition. GPU concurrency must fit the complete host allowance
and pass the GPU rehearsal. A Docker backend is never silently replaced by local
subprocesses.

The worker records accepted semantic actions, fallbacks, timing, checkpoint
state, public/private events, and outcome in an attempt-specific trace. Agent
faults count the game; infrastructure failures abort acceptance. The event command can resume
the frozen schedule after operator recovery.

## Threaded match batches

`Worker.run(jobs, artifacts=None)` consumes an iterable of `MatchJob` records and
yields `MatchExecution` results in input order. It submits at most the admission
capacity at a time, creates separate agent sessions and engine state for every
game, and releases admission on success or failure. A game failure is returned
with its ID so other games can finish. Duplicate or unsafe game IDs are rejected.
Agent startups are serialized across active games to bound model-loading spikes.
Container names include a unique execution ID, including when seeds repeat.

The `match` and `evaluate` CLI commands expose `--concurrency` (default 1).
The default CLI host budget is 9 CPUs, 50 GiB RAM, 10 GiB scratch, and a
48 GiB GPU ceiling. Override those values with measured capacity allocated to
the evaluator. Each Docker table is admitted using inspected image requirements;
actual concurrency may be below `--concurrency`. CPU images cannot see GPUs.
GPU images require `--gpu` and explicit `--gpu-device ID=GIB` capacities, with
one exclusive configured GPU/MIG device per GPU agent. Device capacities must
also fit `--host-gpu-gib`.

With `--artifacts`, the consuming thread writes per-game organizer traces and
accepted outcomes to `attempts.sqlite`. These organizer traces contain private
information and must not be served directly to participants. SQLite connections
do not cross game threads. Use one tournament invocation per output directory;
this batch runner does not implement durable distributed job leases or automatic
crash recovery. The CLI returns a nonzero status when any game fails.

Linux/macOS invocations using a common artifact directory coordinate total match
and startup capacity through `.host-admission` file locks. Concurrent invocations
must use the same capacity and unique game IDs/output namespaces. The OS releases
locks on process exit. Do not remove the lock files while games are active.

## Shared resource admission and durable events

Use a common `--host-lock-dir` for `match`/`evaluate` and `host.lock_dir` in
event manifests to coordinate resources across dispatcher processes. Host
profiles and admission capacities must agree. CPU, RAM, scratch and exclusive
GPU allocations live in an atomically written `leases.json` ledger under that
directory. Without a shared directory, resource accounting covers one process.
Artifact batches use a private `.host-resources` ledger by default.

Match-slot locks are released by the OS after process exit. Resource leases
are released only after confirmed container cleanup; they deliberately survive
crashes and cleanup failures. Stop all dispatchers and confirm removal of their
containers before removing stale entries from `leases.json`. Never clear a
live reservation merely to admit another game.

The `event` command uses the existing Worker dispatcher but accepts games into
its own frozen plan/result journal. It preflights all submitted images and
verifies configuration, source fingerprint and accepted trace hashes on resume.
Use one output directory per event. See [event runtime](event-runtime.md).
