"""Build CPU participants and verify Docker lifecycle, tournament, and resume.

Images are pushed only to a temporary loopback registry. No external publishing
is performed. CUDA verification remains a separate Linux/NVIDIA rehearsal.
"""

import argparse
import json
import subprocess
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from triad_bluff.engine import GameConfig
from triad_bluff.event import preflight, run_event
from triad_bluff.match_worker import run_docker_match
from triad_bluff.resources import ResourceLimits, ResourcePool
from triad_bluff.submissions import inspect_image


def call(*args):
    return subprocess.check_output(args, text=True, cwd=ROOT).strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    if output.exists():
        raise ValueError("use a fresh verification output directory")
    output.mkdir(parents=True)
    call("docker", "info")
    registry = "bluff-cpu-verify-" + uuid.uuid4().hex[:12]
    specs = [
        ("sdk", ROOT.parent / "bluffSDK", []),
        ("benchmark", ROOT.parent / "bluffEngine", []),
        ("own", ROOT.parent / "BluffSDK-agents/agents/bluff-agent", []),
        (
            "heuristic",
            ROOT.parent / "BluffSDK-agents/agents/bluff-baselines",
            ["--build-arg", "POLICY=heuristic"],
        ),
        (
            "random",
            ROOT.parent / "BluffSDK-agents/agents/bluff-baselines",
            ["--build-arg", "POLICY=random"],
        ),
        ("typescript", ROOT.parent / "bluffSDK/templates/typescript", []),
    ]
    call(
        "docker",
        "run",
        "-d",
        "--rm",
        "--name",
        registry,
        "-p",
        "127.0.0.1:0:5000",
        "registry:2",
    )
    try:
        port = call("docker", "port", registry, "5000/tcp").rsplit(":", 1)[1]
        entries = []
        policy = ResourceLimits(ram_bytes=256 * 1024**2, scratch_bytes=64 * 1024**2)
        pool = ResourcePool(8, 2 * 1024**3, 512 * 1024**2)
        reports = {}
        for team, context, extra in specs:
            tag = f"localhost:{port}/bluff-{team}:verify"
            print("Build and preflight " + team, flush=True)
            call(
                "docker",
                "build",
                "--platform",
                "linux/amd64",
                "-t",
                tag,
                "--label",
                "org.triad-bluff.ram-bytes=268435456",
                "--label",
                "org.triad-bluff.scratch-bytes=67108864",
                *extra,
                str(context),
            )
            call("docker", "push", tag)
            meta = json.loads(call("docker", "image", "inspect", tag))[0]
            image = next(
                d for d in meta["RepoDigests"] if d.startswith(f"localhost:{port}/")
            )
            entries.append({"team": team, "image": image})
            item = inspect_image(image, policy)
            reports[team] = preflight(item, GameConfig(), pool)
            preflight(item, GameConfig(players=8, decks=8), pool)
        larger = run_docker_match(
            {
                seat: inspect_image(entries[seat % len(entries)]["image"], policy)
                for seat in range(8)
            },
            43,
            GameConfig(20, players=8, decks=8),
            resource_pool=pool,
            policy=policy,
        )
        assert larger.faults == [] and sum(larger.fallbacks.values()) == 0
        manifest = {
            "appearances": 4,
            "workers": 2,
            "schedule_seed": 42,
            "game": {"max_turns": 100},
            "agent_policy": {
                "ram_bytes": policy.ram_bytes,
                "scratch_bytes": policy.scratch_bytes,
            },
            "host": {
                "cpu": 8,
                "ram_bytes": 2 * 1024**3,
                "scratch_bytes": 512 * 1024**2,
                "lock_dir": str(output / "host-resources"),
            },
            "runtime": {"match_timeout": 120},
            "teams": entries,
        }
        (output / "event.json").write_text(json.dumps(manifest, indent=2) + "\n")
        standings = run_event(manifest, output / "round")
        before = {
            p.name: p.read_bytes() for p in (output / "round/results").glob("*.json")
        }
        assert len(before) == 6
        assert all(row["games"] == 4 and row["fallbacks"] == 0 for row in standings)
        assert all(not json.loads(raw)["faults"] for raw in before.values())
        assert run_event(manifest, output / "round") == standings
        assert before == {
            p.name: p.read_bytes() for p in (output / "round/results").glob("*.json")
        }
        assert not call(
            "docker",
            "ps",
            "-a",
            "--filter",
            "name=triad-bluff-",
            "--format",
            "{{.Names}}",
        )
        report = {
            "passed": True,
            "games": len(before),
            "faults": 0,
            "fallbacks": 0,
            "eight_player_eight_deck_preflight": True,
            "eight_player_eight_deck_match": True,
            "resume_preserves_results": True,
            "preflight": reports,
            "standings": standings,
        }
        (output / "verification.json").write_text(json.dumps(report, indent=2) + "\n")
        print(json.dumps(report, indent=2))
    finally:
        call("docker", "rm", "-f", "-v", registry)


if __name__ == "__main__":
    main()
