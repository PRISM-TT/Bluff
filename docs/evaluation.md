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
run_docker_match({0: "team-a@sha256:...", 1: "team-b@sha256:...", 2: "...", 3: "..."}, seed=1)
```

The Docker argv disables networking, uses a read-only root, drops capabilities,
sets `no-new-privileges`, runs as a non-root UID, applies CPU/RAM/process/tmpfs
limits, and uses `--rm`. GPU memory accounting is admission accounting, not a
hardware VRAM partition; keep one controlled match active until GPU rehearsal is
complete. A Docker backend is never silently replaced by local subprocesses.

The worker records accepted semantic actions, fallbacks, timing, checkpoint
state, public/private events, and outcome in an attempt-specific trace. Agent
faults count the game; infrastructure failures require a bounded retry of the
frozen job.
