"""Sample Windows host, Docker agent containers and NVIDIA load for a rehearsal."""
import ctypes
import json
import re
import subprocess
import sys
import threading
import time
from ctypes import wintypes
from pathlib import Path


def command(argv):
    result = subprocess.run(argv, capture_output=True, text=True, timeout=15, check=False)
    if result.returncode:
        raise RuntimeError(result.stderr.strip()[-1000:])
    return result.stdout.strip()


def memory_bytes(value):
    match = re.fullmatch(r'\s*([0-9.]+)\s*([A-Za-z]+)\s*', value)
    if not match:
        raise ValueError('Unrecognized Docker memory value: ' + value)
    number, unit = match.groups()
    return float(number) * {
        'B': 1, 'KiB': 1024, 'MiB': 1024**2, 'GiB': 1024**3,
        'kB': 1000, 'MB': 1000**2, 'GB': 1000**3,
    }[unit]


class MemoryStatus(ctypes.Structure):
    _fields_ = [('length', wintypes.DWORD), ('load', wintypes.DWORD)] + [
        (name, ctypes.c_ulonglong) for name in (
            'total', 'available', 'page_total', 'page_available',
            'virtual_total', 'virtual_available', 'extended_available',
        )
    ]


class HostLoad:
    def __init__(self):
        self.previous = self.times()

    @staticmethod
    def times():
        values = [ctypes.c_ulonglong() for _ in range(3)]
        if not ctypes.windll.kernel32.GetSystemTimes(*[ctypes.byref(v) for v in values]):
            raise ctypes.WinError()
        return [value.value for value in values]

    def sample(self):
        now = self.times()
        idle, kernel, user = [a-b for a, b in zip(now, self.previous)]
        self.previous = now
        total = kernel + user
        memory = MemoryStatus()
        memory.length = ctypes.sizeof(memory)
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(memory)):
            raise ctypes.WinError()
        return {
            'host_cpu_percent': (100*(total-idle)/total) if total else 0,
            'host_ram_used_bytes': memory.total-memory.available,
            'host_ram_total_bytes': memory.total,
        }


def monitor(directory, stop, interval=5):
    host = HostLoad()
    with (directory / 'load-samples.jsonl').open('a', encoding='utf-8') as stream:
        while not stop.is_set():
            started = time.monotonic()
            row = {'timestamp': time.time(), **host.sample()}
            try:
                raw = command(['docker', 'stats', '--no-stream', '--format', '{{json .}}'])
                containers = [json.loads(line) for line in raw.splitlines() if line]
                containers = [c for c in containers if c['Name'].startswith('triad-bluff-')]
                row['containers'] = containers
                row['agent_containers'] = len(containers)
                row['agent_cpu_core_percent'] = sum(float(c['CPUPerc'].strip('%')) for c in containers)
                row['agent_ram_bytes'] = sum(memory_bytes(c['MemUsage'].split('/')[0]) for c in containers)
                gpu = command(['nvidia-smi', '--query-gpu=utilization.gpu,memory.used,temperature.gpu,power.draw',
                               '--format=csv,noheader,nounits']).splitlines()[0]
                util, memory, temperature, power = [v.strip() for v in gpu.split(',')]
                row.update(gpu_percent=float(util), gpu_ram_bytes=float(memory)*1024**2,
                           gpu_temperature_c=float(temperature), gpu_power_watts=float(power))
            except Exception as exc:  # noqa: BLE001 - record sampling failures without stopping safety monitoring
                row['sampling_error'] = f'{type(exc).__name__}: {exc}'
            row['probe_seconds'] = time.monotonic()-started
            stream.write(json.dumps(row)+'\n')
            stream.flush()
            stop.wait(max(0.1, interval-row['probe_seconds']))


if __name__ == '__main__':
    run_directory = Path(sys.argv[1])
    sample_directory = run_directory / 'monitor-v2'
    sample_directory.mkdir(exist_ok=True)
    stop = threading.Event()
    probe = threading.Thread(target=monitor, args=(sample_directory, stop), daemon=True)
    probe.start()
    try:
        while json.loads((run_directory/'run-status.json').read_text())['status'] == 'running':
            time.sleep(2)
    finally:
        stop.set()
        probe.join(timeout=35)
