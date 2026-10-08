"""Additional real-container checks after verify_docker.py completed."""

import argparse
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from verify_docker import ENGINE_ROOT, ROOT

sys.path.insert(0, str(ENGINE_ROOT / "src"))
from triad_bluff import protocol
from triad_bluff.engine import GameConfig
from triad_bluff.event import preflight, run_event
from triad_bluff.resources import ResourceLimits, ResourcePool
from triad_bluff.submissions import docker_run_command, inspect_image


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output", type=Path, default=ROOT / "evaluation" / "docker-verification"
    )
    output = parser.parse_args().output.resolve()
    manifest = json.loads((output / "event.json").read_text())
    policy = ResourceLimits(**manifest["agent_policy"])
    pool = ResourcePool(**manifest["host"])
    reports = {}
    for entry in manifest["teams"]:
        print("Eight players / eight decks preflight: " + entry["team"], flush=True)
        reports[entry["team"]] = preflight(
            inspect_image(entry["image"], policy), GameConfig(players=8, decks=8), pool
        )
    ml = inspect_image(
        next(e["image"] for e in manifest["teams"] if e["team"] == "ml"), policy
    )
    command = docker_run_command(ml.image, 0, ml.limits)
    message = protocol.build_initialize(
        "negative-gpu", 0, "negative-gpu-d1", 2, config=GameConfig(2).to_dict()
    )
    result = subprocess.run(
        command,
        input=protocol.dumps_line(message) + "\n",
        capture_output=True,
        text=True,
        timeout=90,
        check=False,
    )
    assert result.returncode != 0 and not result.stdout.strip()
    assert "CUDA is required" in result.stderr
    reports["gpu_unavailable_rejected"] = True
    before = {
        p.name: p.read_bytes() for p in (output / "round" / "results").glob("*.json")
    }
    run_event(manifest, output / "round")
    after = {
        p.name: p.read_bytes() for p in (output / "round" / "results").glob("*.json")
    }
    assert before == after
    reports["resume_preserves_results"] = True
    remaining = subprocess.check_output(
        [
            "docker",
            "ps",
            "-a",
            "--filter",
            "name=triad-bluff-",
            "--format",
            "{{.Names}}",
        ],
        text=True,
    ).strip()
    assert not remaining, remaining
    reports["no_remaining_agent_containers"] = True
    (output / "additional-checks.json").write_text(json.dumps(reports, indent=2))
    print("All boundary, GPU rejection, resume and cleanup checks passed", flush=True)


if __name__ == "__main__":
    main()
