"""Published resource limits and host-wide admission accounting."""

from __future__ import annotations

from dataclasses import dataclass
from threading import Lock


@dataclass(frozen=True)
class ResourceLimits:
    cpu: float = 1.0
    ram_bytes: int = 4 * 1024**3
    gpu_bytes: int = 8 * 1024**3
    scratch_bytes: int = 1024**3
    max_processes: int = 128
    startup_seconds: float = 60.0
    decision_seconds: float = 5.0


class HostAdmission:
    def __init__(self, capacity: int = 1) -> None:
        if capacity < 1:
            raise ValueError("capacity must be positive")
        self._capacity = capacity
        self._active = 0
        self._lock = Lock()

    def acquire(self) -> bool:
        with self._lock:
            if self._active >= self._capacity:
                return False
            self._active += 1
            return True

    def release(self) -> None:
        with self._lock:
            if self._active <= 0:
                raise RuntimeError("admission released without acquire")
            self._active -= 1

    @property
    def active(self) -> int:
        with self._lock:
            return self._active
