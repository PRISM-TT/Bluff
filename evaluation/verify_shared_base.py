"""Verify size exemption and CUDA lifecycle using a locally published base.

No games are scheduled. The supplied base must be in a loopback-only registry;
this command publishes a small fixture there and checks official preflight.
"""

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from triad_bluff.engine import GameConfig
from triad_bluff.event import preflight
from triad_bluff.image_size import measure_submission_image
from triad_bluff.resources import ResourceLimits, ResourcePool
from triad_bluff.submissions import inspect_image, validate_image_reference


def call(*args):
    return subprocess.check_output(args, text=True, stderr=subprocess.STDOUT).strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    validate_image_reference(args.base)
    if not args.base.startswith("127.0.0.1:"):
        raise ValueError("verification may publish only to a loopback registry")
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    context = output / "participant"
    if context.exists():
        raise ValueError("use a fresh output directory")
    source = ROOT.parent / "bluffMLEngine/agents/bluff-ml-agent"
    shutil.copytree(source / "src", context / "src")
    shutil.copy(source / "train.py", context / "train.py")
    # Train before copying the inference assets, so training-generated cache files
    # do not enter the participant image. The runtime base contains no weights.
    context.joinpath("submission.json").write_text(
        json.dumps(
            {
                "game": "triad-bluff-v1",
                "protocol_version": "1.0",
                "entrypoint": ["python", "src/agent.py"],
                "compute": {"cpu": 1, "gpu": True},
            }
        )
        + "\n"
    )
    shutil.copy(ROOT.parent / "bluffSDK/Dockerfile.gpu.shared", context / "Dockerfile")
    training = output / "Dockerfile.train"
    training.write_text(
        f"FROM {args.base}\nWORKDIR /app\nCOPY src/ ./src/\n"
        "COPY train.py ./\nRUN python train.py\n"
    )
    training_tag = "prism-bluff-shared-base-train:20261014"
    call(
        "docker",
        "build",
        "--platform",
        "linux/amd64",
        "-f",
        str(training),
        "-t",
        training_tag,
        str(context),
    )
    container = call("docker", "create", training_tag)
    try:
        call("docker", "cp", container + ":/app/models", str(context / "models"))
    finally:
        call("docker", "rm", container)
    registry = args.base.split("/", 1)[0]
    tag = registry + "/bluff-shared-fixture:20261014"
    call(
        "docker",
        "build",
        "--platform",
        "linux/amd64",
        "--build-arg",
        "BLUFF_DEPENDENCY_BASE=" + args.base,
        "-t",
        tag,
        str(context),
    )
    call("docker", "push", tag)
    meta = json.loads(call("docker", "image", "inspect", tag))[0]
    image = next(r for r in meta["RepoDigests"] if r.startswith(registry + "/"))
    sizes = measure_submission_image(image, [args.base])
    assert sizes["ok"] and sizes["total_bytes"] > 3 * 1024**3 // 2
    try:
        inspect_image(image)
    except ValueError as exc:
        assert "1.5 GiB" in str(exc)
        legacy_rejected = True
    else:
        raise AssertionError("legacy admission should reject the large full image")
    policy = ResourceLimits(gpu_bytes=1024**3)
    submission = inspect_image(image, policy, approved_bases=[args.base])
    gpu = call(
        "nvidia-smi", "--query-gpu=uuid,memory.total", "--format=csv,noheader,nounits"
    ).splitlines()[0]
    device, mib = gpu.split(",")
    pool = ResourcePool(
        1, 1024**3, 134217728, {device.strip(): int(float(mib) * 1024**2)}
    )
    try:
        lifecycle = preflight(submission, GameConfig(), pool)
    finally:
        pool.close()
    assert lifecycle["lifecycle_passed"]
    initial = lifecycle["ready_state"]
    assert initial["cuda_self_test"] and initial["device"] == "cuda:0"
    report = {
        "passed": True,
        "image": image,
        "size": sizes,
        "legacy_whole_image_rejected": legacy_rejected,
        "preflight": lifecycle,
    }
    (output / "verification.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
