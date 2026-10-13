"""Warm execution lifetime, reservation, rotation, and teardown regressions."""

import sys
from pathlib import Path

import pytest

from triad_bluff import local_runner, match_worker
from triad_bluff.engine import GameConfig
from triad_bluff.local_runner import CleanupError, PersistentAgentPool
from triad_bluff.resources import ResourceLimits, ResourcePool
from triad_bluff.submissions import ImageSubmission
from triad_bluff.worker import MatchJob, Worker

FIXTURE = Path(__file__).parent / "fixture_agent.py"


def track_processes(monkeypatch):
    started = []
    original = local_runner.AgentProcess

    class Tracked(original):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            started.append(self)

    monkeypatch.setattr(local_runner, "AgentProcess", Tracked)
    return started


def test_worker_reuses_processes_and_closes_early(monkeypatch):
    started = track_processes(monkeypatch)
    commands = {s: [sys.executable, str(FIXTURE)] for s in range(4)}
    jobs = [
        MatchJob(f"g{i}", i, commands, GameConfig(12), "local", True) for i in range(8)
    ]
    results = Worker().run(jobs)
    try:
        for _ in range(3):
            result = next(results)
            assert result.error is None
            assert not result.result.faults
        assert len(started) == 4
        assert all(p.proc.poll() is None for p in started)
    finally:
        results.close()
    assert all(p.proc.poll() is not None for p in started)


def test_docker_commands_and_lease_survive_games_and_seat_rotations(monkeypatch):
    started = track_processes(monkeypatch)
    containers = []

    def command(image, seat, *_args, **_kwargs):
        containers.append((image, seat))
        return [sys.executable, str(FIXTURE), image]

    monkeypatch.setattr(match_worker, "docker_available", lambda: True)
    monkeypatch.setattr(match_worker, "docker_run_command", command)
    resources = ResourcePool(4, 16 * 1024**3, 4 * 1024**3)
    images = {
        s: ImageSubmission(
            "registry/team@sha256:" + str(s) * 64, str(s), ResourceLimits()
        )
        for s in range(4)
    }
    warm = PersistentAgentPool()
    try:
        first = match_worker.run_docker_match(
            images, 1, GameConfig(12), resource_pool=resources, persistent_pool=warm
        )
        token = warm.resource_token
        pids = {s: p.proc.pid for s, p in warm.processes.items()}
        rotated = {s: images[(s + 1) % 4] for s in range(4)}
        second = match_worker.run_docker_match(
            rotated, 2, GameConfig(12), resource_pool=resources, persistent_pool=warm
        )
        assert not first.faults and not second.faults
        assert len(containers) == len(started) == 4
        assert warm.resource_token == token
        assert len(resources.leases) == 1
        assert {s: p.proc.pid for s, p in warm.processes.items()} == {
            s: pids[(s + 1) % 4] for s in range(4)
        }
        assert resources.acquire([ResourceLimits()]) is None
        # A crashed seat is replaced without replacing its healthy peers.
        warm.processes[0].proc.kill()
        warm.processes[0].proc.wait(timeout=5)
        third = match_worker.run_docker_match(
            rotated, 3, GameConfig(12), resource_pool=resources, persistent_pool=warm
        )
        assert not third.faults
        assert len(started) == 5
    finally:
        warm.close()
    assert not resources.leases
    assert resources.used == [0, 0, 0]
    assert all(p.proc.poll() is not None for p in started)


def test_failed_cleanup_keeps_warm_docker_lease_quarantined(monkeypatch):
    resources = ResourcePool(4, 16 * 1024**3, 4 * 1024**3)
    warm = PersistentAgentPool()
    warm.resource_pool = resources
    warm.resource_token = resources.acquire([ResourceLimits()] * 4)[0]

    class Uncertain:
        def close(self):
            raise CleanupError("container removal unconfirmed")

    warm.processes[0] = Uncertain()
    with pytest.raises(CleanupError, match="unconfirmed"):
        warm.close()
    warm.close()
    assert warm.cleanup_failed
    assert resources.used[0] == 4
    assert resources.acquire([ResourceLimits()]) is None


def test_legacy_peer_exiting_after_done_restarts_without_fallbacks():
    agent = FIXTURE.read_text() + "    if kind == 'game_over': break\n"
    warm = PersistentAgentPool()
    commands = {s: [sys.executable, "-c", agent] for s in range(4)}
    try:
        for i in range(4):
            result = local_runner.run_commands(
                commands, i, GameConfig(12), persistent_pool=warm
            )
            assert not result.faults
            assert not any(result.fallbacks.values())
    finally:
        warm.close()
