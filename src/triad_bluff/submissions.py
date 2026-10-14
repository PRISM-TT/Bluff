"""Manifest and safe-source intake checks for Bluff submissions."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import tarfile
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from .limits import MAX_SUBMISSION_BYTES, validate_image_size
from .resources import ResourceLimits

IDENTITY = "triad-bluff-v1"
Backend = Literal["docker", "local"]


def sha256_path(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return "sha256:" + digest.hexdigest()


def validate_manifest(root: str | Path) -> dict[str, Any]:
    path = Path(root) / "submission.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if manifest.get("game") != IDENTITY:
        raise ValueError("manifest game must be triad-bluff-v1")
    if manifest.get("protocol_version") != "1.0":
        raise ValueError("manifest protocol_version must be 1.0")
    entrypoint = manifest.get("entrypoint")
    if (
        not isinstance(entrypoint, list)
        or not entrypoint
        or not all(isinstance(item, str) for item in entrypoint)
    ):
        raise ValueError("entrypoint must be a non-empty argv array")
    if not (Path(root) / "Dockerfile").is_file():
        raise ValueError("Dockerfile is required")
    compute = manifest.get("compute")
    if (
        not isinstance(compute, dict)
        or not isinstance(compute.get("cpu"), (int, float))
        or compute["cpu"] <= 0
    ):
        raise ValueError("manifest compute.cpu must be positive")
    if not isinstance(compute.get("gpu", False), bool):
        raise TypeError("manifest compute.gpu must be boolean")
    target = Path(root) / entrypoint[-1]
    if not target.exists():
        raise ValueError("entrypoint target does not exist")
    return manifest


def docker_available() -> bool:
    return shutil.which("docker") is not None


def validate_image_reference(image: str) -> str:
    if not isinstance(image, str) or not re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9._:/-]*@sha256:[0-9a-f]{64}", image
    ):
        raise ValueError(
            "image must be registry/repository@sha256:<64 lowercase hex digits>"
        )
    return image


@dataclass(frozen=True)
class ImageSubmission:
    image: str
    image_id: str
    limits: ResourceLimits


def inspect_image(
    image: str, policy: ResourceLimits | None = None, approved_bases=()
) -> ImageSubmission:
    validate_image_reference(image)
    policy = policy or ResourceLimits()
    result = subprocess.run(
        ["docker", "image", "inspect", image],
        capture_output=True,
        text=True,
        timeout=15,
        check=True,
    )
    data = json.loads(result.stdout)[0]
    validate_image_size(data, image, approved_bases)
    if data.get("Os") != "linux" or data.get("Architecture") != "amd64":
        raise ValueError("submission must be a linux/amd64 image")
    if image not in data.get("RepoDigests", []):
        raise ValueError("image inspect did not confirm submitted immutable digest")
    config = data.get("Config", {})
    if not isinstance(config.get("Entrypoint"), list) or not config["Entrypoint"]:
        raise ValueError("image requires exec-form ENTRYPOINT")
    if config["Entrypoint"][0] in ("/bin/sh", "sh", "/bin/bash", "bash"):
        raise ValueError(
            "shell entrypoints are unsupported; use exec-form agent command"
        )
    if config.get("User") not in ("10000", "10000:10000"):
        raise ValueError("image must declare USER 10000:10000")
    labels = config.get("Labels") or {}
    prefix = "org.triad-bluff."
    if (
        labels.get(prefix + "protocol") != "1.0"
        or labels.get(prefix + "runtime") != "2"
    ):
        raise ValueError("image must declare protocol=1.0 and runtime=2 labels")
    gpu = labels.get(prefix + "gpu")
    if gpu not in ("true", "false"):
        raise ValueError("gpu label must be true or false")
    limits = ResourceLimits(
        cpu=float(labels[prefix + "cpu"]),
        ram_bytes=int(labels[prefix + "ram-bytes"]),
        scratch_bytes=int(labels[prefix + "scratch-bytes"]),
        gpu_bytes=int(labels[prefix + "gpu-bytes"]),
        max_processes=policy.max_processes,
        startup_seconds=policy.startup_seconds,
        decision_seconds=policy.decision_seconds,
    )
    if (limits.gpu_bytes > 0) != (gpu == "true"):
        raise ValueError("gpu flag and requested GPU memory disagree")
    for field in ("cpu", "ram_bytes", "scratch_bytes", "gpu_bytes"):
        if getattr(limits, field) > getattr(policy, field):
            raise ValueError("image exceeds event per-agent " + field + " limit")
    return ImageSubmission(image, data["Id"], limits)


def docker_run_command(
    image: str,
    seat: int,
    limits: Any,
    gpu: bool = False,
    gpu_device: str | None = None,
    execution_id: str | None = None,
) -> list[str]:
    """Build the official non-networked, non-root container argv."""
    validate_image_reference(image)
    if gpu and not gpu_device:
        raise ValueError("GPU agents require an explicitly allocated device")
    command = [
        "docker",
        "run",
        "--rm",
        "--interactive",
        "--pull=never",
        "--network=none",
        "--read-only",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--user",
        "10000:10000",
        "--cpus",
        str(limits.cpu),
        "--memory",
        str(limits.ram_bytes),
        "--memory-swap",
        str(limits.ram_bytes),
        "--pids-limit",
        str(limits.max_processes),
        "--tmpfs",
        f"/tmp:rw,noexec,nosuid,size={limits.scratch_bytes}",
        "--env",
        "HOME=/tmp",
        "--env",
        "XDG_CACHE_HOME=/tmp/.cache",
        "--env",
        "PYTHONUNBUFFERED=1",
        "--env",
        "PYTHONDONTWRITEBYTECODE=1",
        "--log-driver=none",
        "--stop-timeout",
        "2",
        "--name",
        f"triad-bluff-{execution_id or uuid.uuid4().hex}-seat-{seat}",
    ]
    if gpu_device:
        if not re.fullmatch(r"[A-Za-z0-9._/-]+", gpu_device):
            raise ValueError("invalid allocated GPU device identifier")
        command.extend(["--gpus", "device=" + gpu_device])
        command.extend(
            [
                "--env",
                "NVIDIA_VISIBLE_DEVICES=" + gpu_device,
                "--env",
                "CUDA_VISIBLE_DEVICES=0",
                "--env",
                "BLUFF_GPU_MEMORY_BYTES=" + str(limits.gpu_bytes),
            ]
        )
    else:
        # Also override image-provided NVIDIA visibility on hosts whose
        # default OCI runtime is NVIDIA-capable.
        command.extend(
            ["--env", "NVIDIA_VISIBLE_DEVICES=void", "--env", "CUDA_VISIBLE_DEVICES="]
        )
    command.append(image)
    return command


def resolve_backend(backend: Backend, trusted_development: bool = False) -> Backend:
    if backend not in ("local", "docker"):
        raise ValueError("backend must be local or docker")
    if backend == "local" and not trusted_development:
        raise RuntimeError(
            "local subprocess execution is trusted-development-only; use Docker for evaluation"
        )
    if backend == "docker" and not docker_available():
        raise RuntimeError("Docker is required for official evaluation")
    return backend


def safe_extract_tar(
    archive: str | Path,
    destination: str | Path,
    max_total_bytes: int = MAX_SUBMISSION_BYTES,
    max_file_bytes: int = MAX_SUBMISSION_BYTES,
) -> Path:
    """Extract a bounded source archive, rejecting traversal, links, and duplicates."""
    if Path(archive).stat().st_size > MAX_SUBMISSION_BYTES:
        raise ValueError("archive exceeds 1.5 GiB complete-submission limit")
    max_total_bytes = min(max_total_bytes, MAX_SUBMISSION_BYTES)
    max_file_bytes = min(max_file_bytes, MAX_SUBMISSION_BYTES)
    target = Path(destination).resolve()
    target.mkdir(parents=True, exist_ok=False)
    total = 0
    seen: set[str] = set()
    with tarfile.open(archive, "r:*") as stream:
        for member in stream:
            name = Path(member.name)
            if name.is_absolute() or ".." in name.parts or member.name in seen:
                raise ValueError("unsafe or duplicate archive path")
            if member.issym() or member.islnk() or not member.isfile():
                raise ValueError("archive contains unsupported link or special file")
            if member.size > max_file_bytes or total + member.size > max_total_bytes:
                raise ValueError("archive exceeds extraction limits")
            output = (target / name).resolve()
            if target not in output.parents:
                raise ValueError("archive path escapes destination")
            output.parent.mkdir(parents=True, exist_ok=True)
            source = stream.extractfile(member)
            if source is None:
                raise ValueError("archive member has no data")
            with output.open("wb") as destination_stream:
                remaining = member.size
                while remaining:
                    block = source.read(min(1024 * 1024, remaining))
                    if not block:
                        raise ValueError("truncated archive member")
                    destination_stream.write(block)
                    remaining -= len(block)
            seen.add(member.name)
            total += member.size
    return target
