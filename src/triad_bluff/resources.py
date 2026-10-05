"""Published resource limits and host-wide admission accounting."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from threading import Condition, Lock, Semaphore, local

from .host_slots import HostSlots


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
    def __init__(self, capacity: int = 1, lock_dir: Path | None = None) -> None:
        if isinstance(capacity, bool) or not isinstance(capacity, int) or capacity < 1:
            raise ValueError("capacity must be a positive integer")
        self._capacity = capacity
        self._active = 0
        self._lock = Lock()
        self._changed = Condition(self._lock)
        self._startup = Semaphore(1)
        self._held = local()
        self._host_slots = (
            None if lock_dir is None else HostSlots(lock_dir, {"capacity": capacity})
        )

    @property
    def capacity(self) -> int:
        return self._capacity

    def acquire(self) -> bool:
        with self._lock:
            if self._active >= self._capacity:
                return False
            self._active += 1
        if self._host_slots is not None:
            try:
                slot = self._host_slots.acquire("match", self.capacity, 0.0)
            except BaseException:
                self._release_local()
                raise
            if slot is None:
                self._release_local()
                return False
            self._held.match = slot
        return True

    def acquire_blocking(self) -> None:
        with self._changed:
            self._changed.wait_for(lambda: self._active < self.capacity)
            self._active += 1
        if self._host_slots is not None:
            try:
                self._held.match = self._host_slots.acquire(
                    "match", self.capacity, None
                )
            except BaseException:
                self._release_local()
                raise

    def release(self) -> None:
        if self._host_slots is not None:
            self._held.match.close()
            del self._held.match
        self._release_local()

    def _release_local(self) -> None:
        with self._changed:
            if self._active <= 0:
                raise RuntimeError("admission released without acquire")
            self._active -= 1
            self._changed.notify()

    @contextmanager
    def startup(self):
        with self._startup:
            slot = None
            try:
                if self._host_slots is not None:
                    slot = self._host_slots.acquire("startup", 1, None)
                yield
            finally:
                if slot is not None:
                    slot.close()

    def close(self) -> None:
        if self._host_slots is not None:
            self._host_slots.close()

    @property
    def active(self) -> int:
        with self._lock:
            return self._active
