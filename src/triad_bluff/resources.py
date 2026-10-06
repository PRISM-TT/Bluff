"""Declared per-agent limits and atomic host-wide resource reservations."""
from dataclasses import dataclass
import math
from threading import Lock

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
        if type(self.cpu) not in (int, float) or not math.isfinite(self.cpu) or self.cpu <= 0:
            raise ValueError('cpu must be finite and positive')
        for field in ('ram_bytes', 'scratch_bytes', 'max_processes'):
            value = getattr(self, field)
            if type(value) is not int or value <= 0:
                raise ValueError(field + ' must be positive integer')
        if type(self.gpu_bytes) is not int or self.gpu_bytes < 0:
            raise ValueError('gpu_bytes must be nonnegative integer')
        if any(type(v) not in (int, float) or not math.isfinite(v) or v <= 0 for v in (self.startup_seconds, self.decision_seconds)):
            raise ValueError('deadlines must be finite and positive')

class HostAdmission:
    def __init__(self, capacity=1):
        if capacity < 1:
            raise ValueError('capacity must be positive')
        self._capacity, self._active, self._lock = capacity, 0, Lock()
    def acquire(self):
        with self._lock:
            if self._active >= self._capacity:
                return False
            self._active += 1
            return True
    def release(self):
        with self._lock:
            if not self._active:
                raise RuntimeError('admission released without acquire')
            self._active -= 1
    @property
    def active(self):
        with self._lock:
            return self._active

class ResourcePool:
    """One exclusive configured GPU/MIG identifier per GPU agent; no sharing."""
    def __init__(self, cpu, ram_bytes, scratch_bytes, gpu_devices=None):
        self.total = (float(cpu), int(ram_bytes), int(scratch_bytes))
        if any(v <= 0 for v in self.total) or not math.isfinite(self.total[0]):
            raise ValueError('host capacity must be positive')
        self.used = [0., 0, 0]
        self.gpus = dict(gpu_devices or {})  # device identifier -> physical/partition bytes
        if any(not isinstance(k, str) or not k or type(v) is not int or v <= 0 for k, v in self.gpus.items()):
            raise ValueError('invalid GPU device capacities')
        self.busy = set()
        self.leases = {}
        self.lock = Lock()
        self.counter = 0

    def acquire(self, requirements):
        requested = (sum(x.cpu for x in requirements), sum(x.ram_bytes for x in requirements),
                     sum(x.scratch_bytes for x in requirements))
        if any(a > b for a, b in zip(requested, self.total)):
            raise ValueError('one match exceeds host CPU/RAM/scratch capacity')
        with self.lock:
            allocations = [None] * len(requirements)
            selected = set()
            for index in sorted(range(len(requirements)), key=lambda i: -requirements[i].gpu_bytes):
                need = requirements[index].gpu_bytes
                if not need:
                    continue
                capable = sorted((mem, dev) for dev, mem in self.gpus.items() if mem >= need and dev not in selected)
                if not capable:
                    raise ValueError('one match cannot fit configured exclusive GPUs')
                free = [(mem, dev) for mem, dev in capable if dev not in self.busy]
                if not free:
                    return None
                _, dev = free[0]
                selected.add(dev)
                allocations[index] = dev
            if any(a + b > c for a, b, c in zip(self.used, requested, self.total)):
                return None
            self.counter += 1
            token = self.counter
            self.leases[token] = (requested, selected)
            self.used = [a + b for a, b in zip(self.used, requested)]
            self.busy.update(selected)
            return token, allocations

    def release(self, token):
        with self.lock:
            requested, selected = self.leases.pop(token)
            self.used = [a - b for a, b in zip(self.used, requested)]
            self.busy.difference_update(selected)
