"""Allocation-only GPU sharing checks: no games, Docker launches, or CUDA use."""

import importlib.util
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace

import pytest
from triad_bluff.resources import ResourceLimits, ResourcePool
from triad_bluff.submissions import docker_run_command

GIB = 1024**3
ROOT = Path(__file__).resolve().parents[1]


def pool(**options):
    return ResourcePool(
        16, 64 * GIB, 16 * GIB, {"GPU-A": 6 * GIB}, gpu_mode="shared", **options
    )


def request(size=GIB):
    return ResourceLimits(gpu_bytes=size)


def test_four_gpu_agents_share_one_device_and_release_independently():
    resources = pool()
    first = resources.acquire([request(), request()])
    second = resources.acquire([request(), request()])
    assert first[1] == second[1] == ["GPU-A", "GPU-A"]
    assert resources.acquire([request()]) is None
    assert resources.gpu_used["GPU-A"] == {"bytes": 4 * GIB, "agents": 4}
    resources.release(first[0])
    assert resources.busy == {"GPU-A"}
    assert resources.gpu_used["GPU-A"] == {"bytes": 2 * GIB, "agents": 2}
    replacement = resources.acquire([request(), request()])
    resources.release(second[0])
    resources.release(replacement[0])
    assert resources.gpu_used == {} and resources.busy == set()
    assert resources.used == [0, 0, 0]


def test_vram_headroom_blocks_overallocation_with_free_slots():
    resources = pool(gpu_max_agents_per_device=8)
    first = resources.acquire([request(3 * GIB)])
    assert resources.acquire([request(2 * GIB)]) is None
    resources.release(first[0])
    with pytest.raises(ValueError, match="GPU memory/agent capacity"):
        resources.check_capacity([request(3 * GIB), request(2 * GIB)])


def test_threaded_acquisitions_cannot_oversubscribe_device():
    resources = pool()
    start = Barrier(8)

    def acquire(index):
        start.wait(timeout=5)
        return resources.acquire([request()])

    with ThreadPoolExecutor(max_workers=8) as executor:
        reservations = list(executor.map(acquire, range(8)))
    admitted = [reservation for reservation in reservations if reservation]
    assert len(admitted) == 4
    assert resources.gpu_used["GPU-A"] == {"bytes": 4 * GIB, "agents": 4}
    for token, _ in admitted:
        resources.release(token)
    assert resources.gpu_used == {}


def test_search_finds_feasible_assignment_when_greedy_packing_fails():
    resources = ResourcePool(
        16,
        64 * GIB,
        16 * GIB,
        {"GPU-A": 7 * GIB, "GPU-B": 8 * GIB},
        gpu_mode="shared",
        gpu_memory_fraction=1,
    )
    reservation = resources.acquire([request(n * GIB) for n in (6, 5, 3)])
    assert reservation[1] == ["GPU-A", "GPU-B", "GPU-B"]
    resources.release(reservation[0])


def test_persistent_shared_bytes_slots_and_quarantine_cross_process(tmp_path):
    resources = pool(lock_dir=tmp_path)
    token, devices = resources.acquire([request(), request(), request()])
    assert devices == ["GPU-A"] * 3
    code = """import sys
from triad_bluff.resources import ResourcePool, ResourceLimits
g=1024**3
p=ResourcePool(16,64*g,16*g,{'GPU-A':6*g},gpu_mode='shared',lock_dir=sys.argv[1])
assert p.acquire([ResourceLimits(gpu_bytes=g),ResourceLimits(gpu_bytes=g)]) is None
token, devices=p.acquire([ResourceLimits(gpu_bytes=g)])
assert devices==['GPU-A']
p.close() # simulate uncertain cleanup: retain the lease
"""
    subprocess.run(
        [sys.executable, "-c", code, str(tmp_path)],
        check=True,
        timeout=10,
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
    )
    assert resources.acquire([request()]) is None
    resources.release(token)
    assert resources.gpu_used["GPU-A"] == {"bytes": GIB, "agents": 1}
    resources.close()
    resumed = pool(lock_dir=tmp_path)
    assert resumed.gpu_used["GPU-A"] == {"bytes": GIB, "agents": 1}
    assert resumed.acquire([request()] * 4) is None
    with pytest.raises(ValueError, match="different host admission profile"):
        ResourcePool(16, 64 * GIB, 16 * GIB, {"GPU-A": 6 * GIB}, lock_dir=tmp_path)
    resumed.close()


def test_unsatisfied_acquisition_does_not_rewrite_journal(tmp_path):
    resources = pool(lock_dir=tmp_path)
    token, _ = resources.acquire([request()] * 4)
    journal = tmp_path / "leases.json"
    stamp, content = journal.stat().st_mtime_ns, journal.read_bytes()
    assert resources.acquire([request()]) is None
    assert journal.stat().st_mtime_ns == stamp
    assert journal.read_bytes() == content
    stored = json.loads(content)
    assert stored["profile"]["ledger_version"] == 2
    assert stored["leases"][token][1]["GPU-A"] == {"bytes": 4 * GIB, "agents": 4}
    resources.release(token)
    resources.close()


@pytest.mark.parametrize(
    "options",
    [
        {"gpu_mode": "invalid"},
        {"gpu_max_agents_per_device": 0},
        {"gpu_max_agents_per_device": True},
        {"gpu_memory_fraction": 0},
        {"gpu_memory_fraction": float("nan")},
        {"gpu_memory_fraction": 1.1},
    ],
)
def test_bad_policy_rejected(options):
    with pytest.raises(ValueError):
        ResourcePool(4, 16 * GIB, GIB, {"GPU-A": 6 * GIB}, **options)


def test_docker_argv_passes_budget_without_launching_a_container():
    command = docker_run_command(
        "test/image@sha256:" + "a" * 64, 0, request(), True, "GPU-A"
    )
    assert "BLUFF_GPU_MEMORY_BYTES=" + str(GIB) in command
    assert command[command.index("--gpus") + 1] == "device=GPU-A"


def load_budget_module():
    spec = importlib.util.spec_from_file_location(
        "gpu_budget", ROOT / "bluff-ml-agent/src/gpu_budget.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_ml_allocator_budget_without_real_torch_or_gpu(monkeypatch):
    calls = []
    fake = SimpleNamespace(
        cuda=SimpleNamespace(
            get_device_properties=lambda device: SimpleNamespace(total_memory=6 * GIB),
            set_per_process_memory_fraction=lambda fraction, device: calls.append(
                (fraction, device)
            ),
        )
    )
    monkeypatch.setenv("BLUFF_GPU_MEMORY_BYTES", str(GIB))
    assert load_budget_module().configure_gpu_memory(fake) == GIB
    assert calls == [(1 / 6, 0)]


@pytest.mark.parametrize("budget", ["0", "-1", "nonsense", str(7 * GIB)])
def test_invalid_ml_budget_rejected_without_gpu(budget, monkeypatch):
    fake = SimpleNamespace(
        cuda=SimpleNamespace(
            get_device_properties=lambda device: SimpleNamespace(total_memory=6 * GIB)
        )
    )
    monkeypatch.setenv("BLUFF_GPU_MEMORY_BYTES", budget)
    with pytest.raises(RuntimeError, match="Invalid GPU memory budget"):
        load_budget_module().configure_gpu_memory(fake)
