"""Regressions for porting event behavior onto the existing dispatcher."""

import hashlib
import json
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from triad_bluff import cli, protocol
from triad_bluff.engine import GameConfig
from triad_bluff.local_runner import run_commands
from triad_bluff.resources import HostAdmission, ResourceLimits, ResourcePool
from triad_bluff.worker import MatchJob, Worker

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests/fixture_agent.py"


def test_bundled_contracts_match_the_authoritative_source():
    expected = (
        (ROOT / "src/triad_bluff/protocol.py")
        .read_text()
        .replace(
            "from .engine import PROTOCOL_VERSION, RULESET_VERSION",
            'PROTOCOL_VERSION = "1.0"\nRULESET_VERSION = "triad-bluff-v1"',
        )
        .encode()
    )
    for bundle in ("bluff-agent", "bluff-baselines", "bluff-ml-agent"):
        folder = ROOT / bundle / "src/bluff_agent"
        vendor = json.loads((folder / "VENDOR.json").read_text())
        assert (folder / "protocol.py").read_bytes() == expected
        assert vendor == json.loads((folder / "schemas/VENDOR.json").read_text())
        assert (
            vendor["protocol_sha256"]
            == "sha256:" + hashlib.sha256(expected).hexdigest()
        )
        for name, recorded in vendor["schema_sha256"].items():
            raw = (folder / "schemas" / f"{name}.json").read_bytes()
            assert (
                raw == (ROOT / "src/triad_bluff/schemas" / f"{name}.json").read_bytes()
            )
            assert recorded == "sha256:" + hashlib.sha256(raw).hexdigest()


def test_configured_games_use_existing_parallel_worker(tmp_path):
    admission = HostAdmission(2, tmp_path / "admission")
    commands = {seat: [sys.executable, str(FIXTURE)] for seat in range(6)}
    jobs = [
        MatchJob(
            f"g{i}", i, commands, GameConfig(20, players=6, decks=2), "local", True
        )
        for i in range(4)
    ]
    try:
        results = list(
            Worker(admission, host_cpus=12, host_ram_gib=48).run(jobs, tmp_path)
        )
    finally:
        admission.close()
    assert all(result.error is None for result in results), results
    assert all(result.result.faults == [] for result in results)
    assert all(len(result.result.state.outcome.points) == 6 for result in results)
    assert len(list(tmp_path.glob("g*.json"))) == 4


def test_resource_ledger_excludes_another_process_and_retains_quarantine(tmp_path):
    pool = ResourcePool(
        1, 4 * 1024**3, 1024**3, {"GPU-A": 8 * 1024**3}, lock_dir=tmp_path
    )
    requirement = ResourceLimits(gpu_bytes=8 * 1024**3)
    token, _ = pool.acquire([requirement])
    code = """import sys
from triad_bluff.resources import ResourcePool, ResourceLimits
p=ResourcePool(1,4*1024**3,1024**3,{'GPU-A':8*1024**3},lock_dir=sys.argv[1])
assert p.acquire([ResourceLimits(gpu_bytes=8*1024**3)]) is None
p.close()
"""
    try:
        subprocess.run(
            [sys.executable, "-c", code, str(tmp_path)],
            check=True,
            env={**__import__("os").environ, "PYTHONPATH": str(ROOT / "src")},
            timeout=5,
        )
        pool.close()  # Profile closure does not silently release uncertain containers.
        pool = ResourcePool(
            1, 4 * 1024**3, 1024**3, {"GPU-A": 8 * 1024**3}, lock_dir=tmp_path
        )
        assert pool.acquire([requirement]) is None
        pool.release(token)
        token, devices = pool.acquire([requirement])
        assert devices == ["GPU-A"]
        pool.release(token)
    finally:
        pool.close()


def test_match_deadline_includes_waiting_for_startup():
    admission = HostAdmission()
    entered, release = threading.Event(), threading.Event()

    def hold_startup():
        with admission.startup():
            entered.set()
            release.wait(5)

    thread = threading.Thread(target=hold_startup)
    thread.start()
    assert entered.wait(2)
    try:
        result = run_commands(
            {seat: [sys.executable, str(FIXTURE)] for seat in range(4)},
            7,
            GameConfig(2),
            admission=admission,
            match_timeout=0.05,
        )
        assert result.state.outcome is not None
        assert any(f["reason"] == "match_deadline" for f in result.faults)
    finally:
        release.set()
        thread.join(timeout=2)


def test_cli_preserves_parallel_options_with_configurable_rules(capsys):
    assert (
        cli.main(
            [
                "simulate",
                "--games",
                "2",
                "--concurrency",
                "2",
                "--players",
                "8",
                "--decks",
                "8",
                "--max-turns",
                "2",
            ]
        )
        == 0
    )
    rows = [json.loads(row) for row in capsys.readouterr().out.splitlines()]
    assert len(rows) == 2
    assert all(len(row["outcome"]["points"]) == 8 for row in rows)
    assert protocol.parse_line('{"state":1e999}')[1] == "non-finite number"


def test_resource_pool_rejects_profiles_that_would_overcommit(tmp_path):
    pool = ResourcePool(4, 16 * 1024**3, 4 * 1024**3, lock_dir=tmp_path)
    try:
        with pytest.raises(ValueError, match="different host admission profile"):
            ResourcePool(8, 16 * 1024**3, 4 * 1024**3, lock_dir=tmp_path)
    finally:
        pool.close()
