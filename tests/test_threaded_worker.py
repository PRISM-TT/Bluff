from __future__ import annotations

import json
import sys
import threading
from pathlib import Path

import pytest

from triad_bluff import cli, worker
from triad_bluff.engine import GameConfig
from triad_bluff.resources import HostAdmission, ResourceLimits
from triad_bluff.submissions import docker_run_command
from triad_bluff.worker import MatchJob, Worker

FIXTURE = Path(__file__).parent / "fixture_agent.py"


def test_real_subprocess_matches_overlap_and_persist(tmp_path, monkeypatch):
    barrier = threading.Barrier(2)
    original = worker.run_match
    active = peak = 0
    lock = threading.Lock()

    def run(*args, **kwargs):
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
        try:
            barrier.wait(timeout=10)
            return original(*args, **kwargs)
        finally:
            with lock:
                active -= 1

    monkeypatch.setattr(worker, "run_match", run)
    commands = {seat: [sys.executable, str(FIXTURE)] for seat in range(4)}
    jobs = [
        MatchJob(f"g{i}", i, commands, GameConfig(20), "local", True) for i in range(4)
    ]
    admission = HostAdmission(2, tmp_path / ".admission")
    try:
        results = list(Worker(admission).run(jobs, tmp_path))
    finally:
        admission.close()
    assert peak == 2
    assert [r.game_id for r in results] == ["g0", "g1", "g2", "g3"]
    assert all(r.error is None for r in results), results
    assert all(not any(r.result.fallbacks.values()) for r in results)
    assert len(list(tmp_path.glob("g*.json"))) == 4
    assert all(json.loads(p.read_text())["outcome"] for p in tmp_path.glob("g*.json"))


def test_cli_parallel_match_and_single_simulate_compatible(capsys):
    assert cli.main(["simulate", "--seed", "7"]) == 0
    assert "outcome" in json.loads(capsys.readouterr().out)
    assert (
        cli.main(
            [
                "match",
                "--backend",
                "local",
                "--trusted-development",
                "--cmd",
                f'"{sys.executable}" "{FIXTURE}"',
                "--games",
                "4",
                "--concurrency",
                "2",
                "--max-turns",
                "10",
            ]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out.splitlines()[-1]) == {
        "done": 4,
        "failed": 0,
    }


def test_failure_releases_slot_and_other_games_continue(monkeypatch):
    def fail(*args, **kwargs):
        raise RuntimeError("backend unavailable")

    monkeypatch.setattr(worker, "run_match", fail)
    admission = HostAdmission(2)
    jobs = [MatchJob(f"g{i}", i, {}) for i in range(5)]
    results = list(Worker(admission).run(jobs))
    assert len(results) == 5
    assert all("backend unavailable" in r.error for r in results)
    assert admission.active == 0
    with pytest.raises(ValueError, match="duplicate"):
        list(Worker().run([jobs[0], jobs[0]]))


def test_container_names_are_unique_and_capacity_is_checked():
    image = "registry.example/team@sha256:" + "a" * 64
    first = docker_run_command(image, 0, ResourceLimits())
    second = docker_run_command(image, 0, ResourceLimits())
    assert first[first.index("--name") + 1] != second[second.index("--name") + 1]
    with pytest.raises(ValueError, match="CPUs"):
        list(Worker(concurrency=3).run([]))
