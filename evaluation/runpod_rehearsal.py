"""Trusted A40 rehearsal against frozen repository snapshots, with private evidence."""

import argparse
import json
import os
import secrets
import statistics
import subprocess
import sys
import threading
import time
import traceback
from collections import Counter
from dataclasses import asdict
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    root, out = args.root, args.output
    out.mkdir(parents=True, exist_ok=False)
    out.chmod(0o700)
    os.umask(0o077)
    for key in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
        os.environ[key] = "1"
    os.environ["PYTHONUNBUFFERED"] = "1"
    os.environ["BLUFF_GPU_MEMORY_BYTES"] = str(1024**3)
    sys.path.insert(0, str(root / "Bluff/src"))
    from triad_bluff import local_runner
    from triad_bluff import worker as worker_module
    from triad_bluff.engine import GameConfig
    from triad_bluff.replay import atomic_write_json
    from triad_bluff.scheduler import audit_schedule, build_schedule
    from triad_bluff.worker import MatchJob, Worker

    lock = threading.Lock()
    context = threading.local()
    active = {}
    rows = []
    cuda_ready = Counter()
    cuda_acts = Counter()
    stop = threading.Event()

    def emit(name, value):
        with lock:
            with (out / name).open("a") as stream:
                stream.write(json.dumps({"timestamp": time.time(), **value}) + "\n")

    original_request = local_runner.AgentProcess.request
    original_close = local_runner.AgentProcess.close

    def request(process, message, timeout):
        if message["type"] == "initialize":
            process.rehearsal_game = message["game_id"]
            process.rehearsal_seat = message["seat"]
        seat = process.rehearsal_seat
        team = context.seats[seat]
        start = time.monotonic()
        entry = {
            "game_id": message["game_id"],
            "seat": seat,
            "team": team,
            "pid": process.proc.pid,
            "request": message,
        }
        try:
            reply = original_request(process, message, timeout)
            checkpoint = reply.get("agent_state") or {}
            if checkpoint.get("device") == "cuda:0":
                with lock:
                    if message["type"] == "initialize" and checkpoint.get(
                        "cuda_self_test"
                    ):
                        cuda_ready[team] += 1
                    elif message["type"] == "act":
                        cuda_acts[team] += 1
            emit(
                "requests.jsonl",
                {
                    **entry,
                    "elapsed_seconds": time.monotonic() - start,
                    "response": reply,
                },
            )
            return reply
        except BaseException as exc:
            detail = {
                **entry,
                "elapsed_seconds": time.monotonic() - start,
                "error": f"{type(exc).__name__}: {exc}",
                "traceback": traceback.format_exc(),
                "stderr": process.stderr_data.decode("utf-8", errors="replace"),
            }
            emit("requests.jsonl", detail)
            emit("errors.jsonl", {"kind": "agent_request", **detail})
            raise

    def close(process):
        if process.closed:
            return original_close(process)
        before = process.proc.poll()
        try:
            return original_close(process)
        finally:
            emit(
                "agent-exits.jsonl",
                {
                    "game_id": getattr(process, "rehearsal_game", None),
                    "seat": getattr(process, "rehearsal_seat", None),
                    "pid": process.proc.pid,
                    "exit_before_cleanup": before,
                    "exit_after_cleanup": process.proc.poll(),
                    "stderr": process.stderr_data.decode("utf-8", errors="replace"),
                    **process.diagnostics(),
                },
            )

    local_runner.AgentProcess.request = request
    local_runner.AgentProcess.close = close
    original_match = worker_module.run_match

    def measured_match(*params, **options):
        gid = options["game_id"]
        started = time.time()
        tick = time.monotonic()
        with lock:
            active[gid] = started
        emit("progress.jsonl", {"game_id": gid, "status": "running"})
        try:
            return original_match(*params, **options)
        except BaseException as exc:
            emit(
                "errors.jsonl",
                {
                    "game_id": gid,
                    "kind": "organizer_exception",
                    "error": f"{type(exc).__name__}: {exc}",
                    "traceback": traceback.format_exc(),
                },
            )
            raise
        finally:
            context.timing = {
                "started": started,
                "finished": time.time(),
                "elapsed_seconds": time.monotonic() - tick,
            }
            with lock:
                active.pop(gid, None)

    worker_module.run_match = measured_match

    class MeasuredWorker(Worker):
        def _execute(self, job):
            context.seats = roster_by_game[job.game_id]
            execution = super()._execute(job)
            row = {
                "game_id": job.game_id,
                "seats": context.seats,
                **getattr(context, "timing", {}),
                "error": execution.error,
            }
            if execution.result:
                result = execution.result
                row.update(
                    outcome=result.state.outcome.to_dict(),
                    faults=result.faults,
                    fallbacks=result.fallbacks,
                    accepted_actions=len(result.state.trace),
                )
                for fault in result.faults:
                    emit(
                        "errors.jsonl",
                        {"game_id": job.game_id, "kind": "agent_fault", **fault},
                    )
            elif execution.error:
                emit(
                    "errors.jsonl",
                    {
                        "game_id": job.game_id,
                        "kind": "worker_failure",
                        "error": execution.error,
                    },
                )
            atomic_write_json(out / "timings" / (job.game_id + ".json"), row)
            emit("progress.jsonl", {**row, "status": "finished"})
            return execution

    def telemetry():
        while not stop.is_set():
            try:
                with lock:
                    games = dict(active)
                mem = Path("/sys/fs/cgroup/memory/memory.usage_in_bytes")
                cpu = Path("/sys/fs/cgroup/cpu/cpu.stat")
                gpu = subprocess.check_output(
                    [
                        "nvidia-smi",
                        "--query-gpu=memory.used,utilization.gpu,temperature.gpu,power.draw",
                        "--format=csv,noheader,nounits",
                    ],
                    text=True,
                    timeout=5,
                ).strip()
                emit(
                    "resources.jsonl",
                    {
                        "active_matches": games,
                        "gpu": gpu,
                        "pod_ram_bytes": int(mem.read_text()),
                        "cpu_counters": cpu.read_text(),
                    },
                )
            except Exception:
                emit(
                    "errors.jsonl",
                    {"kind": "telemetry", "traceback": traceback.format_exc()},
                )
            stop.wait(2)

    teams = [f"ml-{i}" for i in range(1, 7)] + [f"engine-{i}" for i in range(1, 5)]
    seed = secrets.randbits(256)
    schedule = build_schedule(teams, appearances=20, seed=seed, players=4)
    assert len(schedule) == 50
    roster_by_game = {f"bluff-{g.index:03}": list(g.seats) for g in schedule}
    config = GameConfig(max_turns=1000, players=4, decks=1)
    atomic_write_json(
        out / "plan.json",
        {
            "seed": seed,
            "schedule": [asdict(g) for g in schedule],
            "audit": audit_schedule(schedule, teams, 20),
            "config": config.to_dict(),
            "concurrency": 2,
            "backend": "trusted local subprocess",
            "ml_entrypoint": "bluffMLEngine/agents/bluff-ml-agent/src/agent.py",
            "python": sys.version,
            "torch": subprocess.check_output(
                [sys.executable, "-c", "import torch;print(torch.__version__)"],
                text=True,
            ).strip(),
        },
    )
    jobs = [
        MatchJob(
            f"bluff-{g.index:03}",
            g.seed,
            {
                seat: [
                    sys.executable,
                    str(
                        root
                        / (
                            "bluffMLEngine/agents/bluff-ml-agent/src/agent.py"
                            if team.startswith("ml-")
                            else "bluffEngine/src/benchmark_agent.py"
                        )
                    ),
                ]
                for seat, team in enumerate(g.seats)
            },
            config=config,
            backend="local",
            trusted_development=True,
            timeout=5,
        )
        for g in schedule
    ]
    # Local mode has no per-process CPU enforcement. Eight logical seat slots
    # run tiny one-thread models within the measured 7.65-core Pod quota.
    worker = MeasuredWorker(
        concurrency=2,
        host_cpus=8,
        host_ram_gib=32,
        runtime={"init_timeout": 60, "match_timeout": 600},
    )
    started = time.monotonic()
    atomic_write_json(
        out / "status.json", {"status": "running", "pid": os.getpid(), "games": 50}
    )
    thread = threading.Thread(target=telemetry, daemon=True)
    thread.start()
    try:
        for execution in worker.run(jobs, out / "games"):
            row = json.loads(
                (out / "timings" / (execution.game_id + ".json")).read_text()
            )
            rows.append(row)
            print(
                json.dumps(
                    {
                        "finished": len(rows),
                        "game_id": execution.game_id,
                        "elapsed_seconds": row.get("elapsed_seconds"),
                        "error": execution.error,
                        "faults": len(row.get("faults", [])),
                    }
                ),
                flush=True,
            )
        durations = [r["elapsed_seconds"] for r in rows if "elapsed_seconds" in r]
        summary = {
            "attempted": len(rows),
            "completed": sum(r["error"] is None for r in rows),
            "organizer_failures": [r for r in rows if r["error"]],
            "faults": sum(len(r.get("faults", [])) for r in rows),
            "fallbacks": sum(sum(r.get("fallbacks", {}).values()) for r in rows),
            "total_wall_seconds": time.monotonic() - started,
            "match_seconds": {
                "min": min(durations),
                "median": statistics.median(durations),
                "mean": statistics.fmean(durations),
                "max": max(durations),
                "sum": sum(durations),
            },
            "outcomes": dict(
                Counter(r["outcome"]["reason"] for r in rows if "outcome" in r)
            ),
            "cuda_initializations": dict(cuda_ready),
            "cuda_action_replies": dict(cuda_acts),
        }
        atomic_write_json(out / "summary.json", summary)
        atomic_write_json(out / "status.json", {"status": "completed", **summary})
        print(json.dumps(summary, indent=2), flush=True)
    except BaseException:
        emit(
            "errors.jsonl",
            {"kind": "batch_failure", "traceback": traceback.format_exc()},
        )
        atomic_write_json(
            out / "status.json", {"status": "failed", "completed": len(rows)}
        )
        raise
    finally:
        stop.set()
        thread.join(timeout=10)
        worker.admission.close()
        worker._docker_pool.close()


if __name__ == "__main__":
    main()
