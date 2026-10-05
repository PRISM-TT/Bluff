"""Manifest and safe-source intake checks for Bluff submissions."""

from __future__ import annotations

import hashlib
import json
import shutil
import tarfile
import uuid
from pathlib import Path
from typing import Any, Literal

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


def docker_run_command(
    image: str,
    seat: int,
    limits: Any,
    gpu: bool = False,
    execution_id: str | None = None,
) -> list[str]:
    """Build the official non-networked, non-root container argv."""
    command = [
        "docker",
        "run",
        "--rm",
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
        "--name",
        f"triad-bluff-{execution_id or uuid.uuid4().hex}-seat-{seat}",
    ]
    if gpu:
        command.extend(["--gpus", "all"])
    command.append(image)
    return command


def resolve_backend(backend: Backend, trusted_development: bool = False) -> Backend:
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
    max_total_bytes: int = 512 * 1024 * 1024,
    max_file_bytes: int = 128 * 1024 * 1024,
) -> Path:
    """Extract a bounded source archive, rejecting traversal, links, and duplicates."""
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
