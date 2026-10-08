"""Published resource limits and host-wide admission accounting."""

from __future__ import annotations

import json
import math
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from threading import Condition, Lock, Semaphore, local

from .file_locks import fcntl
from .host_slots import HostSlots
from .replay import atomic_write_json


@dataclass(frozen=True)
class ResourceLimits:
    cpu: float = 1.0
    ram_bytes: int = 4 * 1024**3
    gpu_bytes: int = 0
    scratch_bytes: int = 1024**3
    max_processes: int = 128
    startup_seconds: float = 60.0
    decision_seconds: float = 5.0

    def __post_init__(self):
        if (
            type(self.cpu) not in (int, float)
            or not math.isfinite(self.cpu)
            or self.cpu <= 0
        ):
            raise ValueError("cpu must be finite and positive")
        for field in ("ram_bytes", "scratch_bytes", "max_processes"):
            value = getattr(self, field)
            if type(value) is not int or value <= 0:
                raise ValueError(field + " must be positive integer")
        if type(self.gpu_bytes) is not int or self.gpu_bytes < 0:
            raise ValueError("gpu_bytes must be nonnegative integer")
        if any(
            type(v) not in (int, float) or not math.isfinite(v) or v <= 0
            for v in (self.startup_seconds, self.decision_seconds)
        ):
            raise ValueError("deadlines must be finite and positive")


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
    def startup(self, timeout: float | None = None):
        deadline = None if timeout is None else time.monotonic() + timeout
        acquired = (
            self._startup.acquire()
            if timeout is None
            else self._startup.acquire(timeout=max(0, timeout))
        )
        if not acquired:
            raise TimeoutError("startup admission deadline exceeded")
        try:
            slot = None
            try:
                if self._host_slots is not None:
                    remaining = (
                        None
                        if deadline is None
                        else max(0, deadline - time.monotonic())
                    )
                    slot = self._host_slots.acquire("startup", 1, remaining)
                    if slot is None:
                        raise TimeoutError("host startup admission deadline exceeded")
                yield
            finally:
                if slot is not None:
                    slot.close()
        finally:
            self._startup.release()

    def close(self) -> None:
        if self._host_slots is not None:
            self._host_slots.close()

    @property
    def active(self) -> int:
        with self._lock:
            return self._active


class ResourcePool:
    """Reserve table resources atomically, optionally across organizer processes.

    Persistent leases survive crashes and cleanup failures. An operator must
    confirm container removal before clearing a stale lease from the ledger.
    """

    def __init__(self, cpu, ram_bytes, scratch_bytes, gpu_devices=None, lock_dir=None):
        if type(cpu) not in (int, float) or not math.isfinite(cpu) or cpu <= 0:
            raise ValueError("host CPU capacity must be finite and positive")
        if any(type(v) is not int or v <= 0 for v in (ram_bytes, scratch_bytes)):
            raise ValueError("host RAM/scratch capacities must be positive integers")
        self.total = (float(cpu), ram_bytes, scratch_bytes)
        self.gpus = dict(gpu_devices or {})
        if any(
            not isinstance(k, str) or not k or type(v) is not int or v <= 0
            for k, v in self.gpus.items()
        ):
            raise ValueError("invalid GPU device capacities")
        self.used = [0.0, 0, 0]
        self.busy = set()
        self.leases = {}
        self.lock = Lock()
        self.directory = Path(lock_dir) if lock_dir is not None else None
        self.profile = {"total": list(self.total), "gpus": self.gpus}
        self._slots = None
        if self.directory is not None:
            self._slots = HostSlots(self.directory, self.profile)
            try:
                with self._accounting():
                    pass
            except BaseException:
                self._slots.close()
                raise

    @contextmanager
    def _accounting(self):
        with self.lock:
            if self.directory is None:
                yield
                return
            # Keep a stable lock inode while atomically replacing the lease journal.
            with (self.directory / "ledger.lock").open(
                "a+", encoding="utf-8"
            ) as stream:
                fcntl.flock(stream, fcntl.LOCK_EX)
                ledger = self.directory / "leases.json"
                raw = ledger.read_text(encoding="utf-8") if ledger.exists() else ""
                data = (
                    json.loads(raw) if raw else {"profile": self.profile, "leases": {}}
                )
                if data["profile"] != self.profile and data["leases"]:
                    raise ValueError(
                        "stale resource leases use a different host profile"
                    )
                self.leases = {
                    token: (tuple(req), set(devices))
                    for token, (req, devices) in data["leases"].items()
                }
                self.used = [
                    sum(req[i] for req, _ in self.leases.values()) for i in range(3)
                ]
                self.busy = set().union(
                    *(devices for _, devices in self.leases.values())
                )
                try:
                    yield
                finally:
                    data = {
                        "profile": self.profile,
                        "leases": {
                            token: [list(req), sorted(devices)]
                            for token, (req, devices) in self.leases.items()
                        },
                    }
                    atomic_write_json(ledger, data)

    def _devices(self, requirements, busy):
        allocated = [None] * len(requirements)
        selected = set()
        for index in sorted(
            range(len(requirements)), key=lambda i: -requirements[i].gpu_bytes
        ):
            need = requirements[index].gpu_bytes
            if not need:
                continue
            free = sorted(
                (mem, dev)
                for dev, mem in self.gpus.items()
                if mem >= need and dev not in selected and dev not in busy
            )
            if not free:
                return None
            _, device = free[0]
            allocated[index] = device
            selected.add(device)
        return allocated

    def check_capacity(self, requirements):
        requested = (
            sum(x.cpu for x in requirements),
            sum(x.ram_bytes for x in requirements),
            sum(x.scratch_bytes for x in requirements),
        )
        if any(a > b for a, b in zip(requested, self.total)):
            raise ValueError("one match exceeds host CPU/RAM/scratch capacity")
        if self._devices(requirements, set()) is None:
            raise ValueError("one match cannot fit configured exclusive GPUs")
        return requested

    def acquire(self, requirements):
        requested = self.check_capacity(requirements)
        with self._accounting():
            devices = self._devices(requirements, self.busy)
            if devices is None or any(
                a + b > c for a, b, c in zip(self.used, requested, self.total)
            ):
                return None
            token = uuid.uuid4().hex
            selected = {d for d in devices if d is not None}
            self.leases[token] = (requested, selected)
            self.used = [a + b for a, b in zip(self.used, requested)]
            self.busy.update(selected)
            return token, devices

    def release(self, token):
        with self._accounting():
            requested, selected = self.leases.pop(token)
            self.used = [a - b for a, b in zip(self.used, requested)]
            self.busy.difference_update(selected)

    def close(self):
        if self._slots is not None:
            self._slots.close()
