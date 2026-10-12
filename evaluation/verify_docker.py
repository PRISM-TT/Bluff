"""Build five local submissions, prove CUDA, and run the real event boundary.

No images are published externally. A loopback registry supplies immutable
repository digests required by the submission contract. Run from workspace root.
"""

import argparse
import json
import os
import subprocess
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SDK_ROOT = ROOT.parent / "bluffSDK"
AGENTS_ROOT = ROOT.parent / "BluffSDK-agents/agents"
ENGINE_ROOT = ROOT / "Bluff" if (ROOT / "Bluff" / "src").is_dir() else ROOT
BENCHMARK_ROOT = ROOT / "bluffEngine"
if not (BENCHMARK_ROOT / "src/benchmark_agent.py").is_file():
    BENCHMARK_ROOT = ROOT.parent / "bluffEngine"
OUT = ROOT / "evaluation" / "docker-verification"
sys.path.insert(0, str(ENGINE_ROOT / "src"))
docker_dir = (
    Path(os.environ["LOCALAPPDATA"])
    / "Programs"
    / "DockerDesktop"
    / "resources"
    / "bin"
    if os.environ.get("LOCALAPPDATA")
    else None
)
if docker_dir:
    os.environ["PATH"] = str(docker_dir) + os.pathsep + os.environ["PATH"]


def call(args, *, log=None):
    print("RUN: " + " ".join(args), flush=True)
    if log:
        with (OUT / log).open("w", encoding="utf-8") as stream:
            result = subprocess.run(
                args, cwd=ROOT, stdout=stream, stderr=subprocess.STDOUT, check=False
            )
        if result.returncode:
            print((OUT / log).read_text(encoding="utf-8")[-10000:])
            raise RuntimeError(f"Command failed; see {log}")
        return ""
    return subprocess.check_output(args, cwd=ROOT, text=True).strip()


def save(name, value):
    (OUT / name).write_text(json.dumps(value, indent=2), encoding="utf-8")


def main():
    global OUT
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=OUT)
    parser.add_argument("--workers", type=int, default=1)
    options = parser.parse_args()
    if not 1 <= options.workers <= 64:
        parser.error("--workers must be between 1 and 64")
    OUT = options.output.resolve()
    if (OUT / "round" / "private-plan.json").exists():
        raise RuntimeError(
            "A frozen round already exists here. Use --output with a new directory, or resume event.json with triad_bluff.event."
        )
    OUT.mkdir(parents=True, exist_ok=True)
    info = json.loads(call(["docker", "info", "--format", "{{json .}}"]))
    save(
        "system.json",
        {
            k: info[k]
            for k in (
                "ServerVersion",
                "KernelVersion",
                "OSType",
                "Architecture",
                "NCPU",
                "MemTotal",
            )
        },
    )
    specs = [
        ("own", str(AGENTS_ROOT / "bluff-agent"), []),
        ("benchmark", str(BENCHMARK_ROOT), []),
        (
            "heuristic",
            str(AGENTS_ROOT / "bluff-baselines"),
            ["--build-arg", "POLICY=heuristic"],
        ),
        (
            "random",
            str(AGENTS_ROOT / "bluff-baselines"),
            ["--build-arg", "POLICY=random"],
        ),
        ("ml", str(AGENTS_ROOT / "bluff-ml-agent"), []),
    ]
    registry = "bluff-verify-registry-" + uuid.uuid4().hex[:12]
    call(
        [
            "docker",
            "run",
            "-d",
            "--rm",
            "--name",
            registry,
            "-p",
            "127.0.0.1:0:5000",
            "registry:2",
        ]
    )
    try:
        port = call(["docker", "port", registry, "5000/tcp"]).rsplit(":", 1)[1]
        teams = []
        for team, context, args in specs:
            tag = f"localhost:{port}/bluff-{team}:verify"
            if team in ("own", "benchmark"):
                args += [
                    "--build-arg",
                    "AGENT_RAM_BYTES=268435456",
                    "--build-arg",
                    "AGENT_SCRATCH_BYTES=67108864",
                ]
            call(
                [
                    "docker",
                    "build",
                    "--platform",
                    "linux/amd64",
                    "-t",
                    tag,
                    *args,
                    context,
                ],
                log=f"build-{team}.log",
            )
            call(["docker", "push", tag], log=f"push-{team}.log")
            meta = json.loads(call(["docker", "image", "inspect", tag]))[0]
            image = next(
                d
                for d in meta["RepoDigests"]
                if d.startswith(f"localhost:{port}/bluff-{team}@")
            )
            teams.append({"team": team, "image": image})
            save("images.json", teams)
        from triad_bluff.engine import GameConfig
        from triad_bluff.event import preflight, run_event
        from triad_bluff.resources import ResourceLimits, ResourcePool
        from triad_bluff.submissions import inspect_image

        # Verify the real device exposed by NVIDIA in a container.
        ml = teams[-1]["image"]
        gpu = call(
            [
                "docker",
                "run",
                "--rm",
                "--gpus",
                "all",
                "--entrypoint",
                "nvidia-smi",
                ml,
                "--query-gpu=uuid,name,memory.total",
                "--format=csv,noheader,nounits",
            ]
        )
        device, name, mib = [v.strip() for v in gpu.splitlines()[0].split(",")]
        gpu_bytes = int(mib) * 1024**2
        save(
            "gpu-device.json", {"uuid": device, "name": name, "memory_bytes": gpu_bytes}
        )
        policy = ResourceLimits(
            cpu=1,
            ram_bytes=2 * 1024**3,
            scratch_bytes=128 * 1024**2,
            gpu_bytes=gpu_bytes,
            startup_seconds=90,
            decision_seconds=5,
        )
        pool = ResourcePool(4, 4 * 1024**3, 1024**3, {device: gpu_bytes})
        reports = {}
        for entry in teams:
            print("Preflight " + entry["team"], flush=True)
            reports[entry["team"]] = preflight(
                inspect_image(entry["image"], policy), GameConfig(), pool
            )
            save("preflight.json", reports)
        assert reports["ml"]["ready_state"]["cuda_self_test"]
        assert reports["ml"]["action_states"][-1]["inferences"] >= 2
        training = json.loads(
            call(
                [
                    "docker",
                    "run",
                    "--rm",
                    "--entrypoint",
                    "cat",
                    ml,
                    "/app/models/training.json",
                ]
            )
        )
        save("ml-training.json", training)
        manifest = {
            "appearances": 4,
            "workers": options.workers,
            "game": {
                "players": 4,
                "decks": 1,
                "max_turns": 1000,
                "position_points": [5, 3, 2, 1],
            },
            "agent_policy": {
                "cpu": 1,
                "ram_bytes": 2 * 1024**3,
                "scratch_bytes": 128 * 1024**2,
                "gpu_bytes": gpu_bytes,
                "max_processes": 128,
                "startup_seconds": 90,
                "decision_seconds": 5,
            },
            "host": {
                "cpu": 4,
                "ram_bytes": 4 * 1024**3,
                "scratch_bytes": 1024**3,
                "gpu_devices": {device: gpu_bytes},
            },
            "runtime": {
                "max_restarts": 2,
                "match_timeout": 600,
                "stdout_limit": 64 * 1024**2,
            },
            "teams": teams,
        }
        save("event.json", manifest)
        standings = run_event(manifest, OUT / "round")
        records = [
            json.loads(p.read_text())
            for p in (OUT / "round" / "results").glob("*.json")
        ]
        assert len(records) == 5
        assert all(row["games"] == 4 and row["fallbacks"] == 0 for row in standings)
        assert all(not row["faults"] for row in records)
        print(json.dumps(standings, indent=2), flush=True)
        save(
            "verification.json",
            {
                "passed": True,
                "games": len(records),
                "standings": standings,
                "cuda_preflight": reports["ml"],
                "faults": 0,
                "fallbacks": 0,
            },
        )
    finally:
        call(["docker", "rm", "-f", "-v", registry])


if __name__ == "__main__":
    main()
