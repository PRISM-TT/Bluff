# Evaluation boundary

Local subprocess execution is available only for trusted development:

```python
run_match(commands, seed=1, backend="local", trusted_development=True)
```

Official evaluation uses immutable image digests and Docker:

```python
run_docker_match({0: "team-a@sha256:...", 1: "team-b@sha256:...", 2: "...", 3: "..."}, seed=1)
```

The Docker argv disables networking, uses a read-only root, drops capabilities,
sets `no-new-privileges`, runs as a non-root UID, applies CPU/RAM/process/tmpfs
limits, and uses `--rm`. GPU memory accounting is admission accounting, not a
hardware VRAM partition. GPU concurrency must fit the complete host allowance
and pass the GPU rehearsal. A Docker backend is never silently replaced by local
subprocesses.

The worker records accepted semantic actions, fallbacks, timing, checkpoint
state, public/private events, and outcome in an attempt-specific trace. Agent
faults count the game; infrastructure failures require a bounded retry of the
frozen job.

## Threaded match batches

`Worker.run(jobs, artifacts=None)` consumes an iterable of `MatchJob` records and
yields `MatchExecution` results in input order. It submits at most the admission
capacity at a time, creates separate agent sessions and engine state for every
game, and releases admission on success or failure. A game failure is returned
with its ID so other games can finish. Duplicate or unsafe game IDs are rejected.
Agent startups are serialized across active games to bound model-loading spikes.
Container names include a unique execution ID, including when seeds repeat.

The `match` and `evaluate` CLI commands expose `--concurrency` (default 1).
The default host budget is 9 CPUs, 50 GiB RAM, and 48 GiB GPU allowance. Override
`--host-cpus`, `--host-ram-gib`, and `--host-gpu-gib` with the capacities allocated
to the evaluator. Admission checks all four agents for all concurrent games:
two default CPU games need 8 CPUs and 32 GiB RAM; two GPU games need 64 GiB of GPU
allowance and are rejected on the default host.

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
