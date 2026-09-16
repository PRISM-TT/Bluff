"""Small GPU probe abstraction; admission is accounting, not VRAM partitioning."""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass


@dataclass(frozen=True)
class GpuProbe:
    available: bool
    name: str | None
    memory_bytes: int | None


def probe() -> GpuProbe:
    binary = shutil.which("nvidia-smi")
    if not binary:
        return GpuProbe(False, None, None)
    try:
        result = subprocess.run([binary, "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=5, check=False)
    except OSError:
        return GpuProbe(False, None, None)
    if result.returncode != 0 or not result.stdout.strip():
        return GpuProbe(False, None, None)
    name, _, memory = result.stdout.strip().splitlines()[0].partition(",")
    try:
        memory_bytes = int(memory.strip()) * 1024 * 1024
    except ValueError:
        memory_bytes = None
    return GpuProbe(True, name.strip(), memory_bytes)
