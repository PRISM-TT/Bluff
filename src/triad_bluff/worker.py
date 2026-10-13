"""Bounded threaded execution of independent configured matches."""

from __future__ import annotations

import math
import re
import threading
from collections.abc import Iterable, Iterator
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .concurrency import bounded_map
from .engine import GameConfig
from .local_runner import PersistentAgentPool, RunnerResult
from .match_worker import run_match
from .replay import atomic_write_json, organizer_trace
from .resources import HostAdmission, ResourceLimits, ResourcePool
from .store import Store
from .submissions import ImageSubmission


@dataclass(frozen=True)
class MatchJob:
    game_id: str
    seed: int
    commands: dict[int, list[str] | str | ImageSubmission]
    config: GameConfig | None = None
    backend: str = "docker"
    trusted_development: bool = False
    timeout: float = 5.0
    gpu: bool = False


@dataclass
class MatchExecution:
    game_id: str
    result: RunnerResult | None
    error: str | None = None


class Worker:
    def __init__(
        self,
        admission: HostAdmission | None = None,
        concurrency: int = 1,
        host_cpus: float = 9.0,
        host_ram_gib: float = 50.0,
        host_gpu_gib: float = 48.0,
        resource_pool: ResourcePool | None = None,
        policy: ResourceLimits | None = None,
        runtime: dict[str, Any] | None = None,
        host_scratch_gib: float = 10.0,
    ) -> None:
        self.admission = admission or HostAdmission(concurrency)
        self.host_cpus = host_cpus
        self.host_ram_gib = host_ram_gib
        self.host_gpu_gib = host_gpu_gib
        self.resource_pool = resource_pool
        self.policy = policy
        self.runtime = dict(runtime or {})
        if any(
            not math.isfinite(value) or value < 0
            for value in (host_cpus, host_ram_gib, host_gpu_gib)
        ):
            raise ValueError("host capacities must be finite and non-negative")
        self._docker_pool = resource_pool or ResourcePool(
            host_cpus, int(host_ram_gib * 1024**3), int(host_scratch_gib * 1024**3)
        )

    def can_start(self) -> bool:
        return self.admission.acquire()

    def finish(self) -> None:
        self.admission.release()

    def _check_capacity(self, gpu: bool = False, players: int = 4) -> None:
        # Docker tables use their inspected per-image requirements. The pool
        # can admit fewer matches than the worker count when resources are busy.
        if self.resource_pool is not None:
            return
        limits = ResourceLimits()
        count = self.admission.capacity * players
        if count * limits.cpu > self.host_cpus:
            raise ValueError(f"concurrent games need {count * limits.cpu:g} CPUs")
        if count * limits.ram_bytes / 1024**3 > self.host_ram_gib:
            raise ValueError("concurrent games exceed the host RAM budget")
        if gpu and count * limits.gpu_bytes / 1024**3 > self.host_gpu_gib:
            raise ValueError("concurrent games exceed the host GPU budget")

    def _execute(
        self, job: MatchJob, persistent_pool=None, reclaim_idle=None
    ) -> MatchExecution:
        self.admission.acquire_blocking()
        try:
            if not math.isfinite(job.timeout) or job.timeout <= 0:
                raise ValueError("decision timeout must be finite and positive")
            self._check_capacity(job.gpu, (job.config or GameConfig()).players)
            options = dict(self.runtime)
            options["persistent_pool"] = persistent_pool
            if (
                persistent_pool is not None
                and job.backend != "docker"
                and persistent_pool.resource_token is not None
            ):
                persistent_pool.close()
            if job.backend == "docker":
                options.update(
                    resource_pool=self._docker_pool,
                    policy=self.policy,
                    reclaim_idle=reclaim_idle,
                )
                options.setdefault(
                    "init_timeout", (self.policy or ResourceLimits()).startup_seconds
                )
            result = run_match(
                job.commands,
                job.seed,
                job.config,
                timeout=job.timeout,
                game_id=job.game_id,
                backend=job.backend,
                trusted_development=job.trusted_development,
                gpu=job.gpu,
                admission=self.admission,
                **options,
            )
            return MatchExecution(job.game_id, result)
        except Exception as exc:  # noqa: BLE001 - record one failed game and continue the batch
            return MatchExecution(job.game_id, None, f"{type(exc).__name__}: {exc}")
        finally:
            self.admission.release()

    def run(
        self, jobs: Iterable[MatchJob], artifacts: Path | None = None
    ) -> Iterator[MatchExecution]:
        """Stream ordered results, holding at most capacity jobs/results in RAM.

        Each executor thread owns one reusable table. Persistence happens on
        the consuming thread, so SQLite connections never cross threads.
        """
        self._check_capacity()
        seen: set[str] = set()

        def checked() -> Iterator[MatchJob]:
            for job in jobs:
                if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", job.game_id):
                    raise ValueError("game_id must be a safe, nonempty filename")
                if job.game_id in seen:
                    raise ValueError(f"duplicate game_id: {job.game_id}")
                seen.add(job.game_id)
                yield job

        sessions = threading.local()
        pools = []
        pools_lock = threading.Lock()

        def reclaim_idle():
            with pools_lock:
                snapshot = list(pools)
            for pool in snapshot:
                if pool.lock.acquire(blocking=False):
                    try:
                        pool.close()
                    finally:
                        pool.lock.release()

        def execute(job):
            if not hasattr(sessions, "pool"):
                sessions.pool = PersistentAgentPool()
                with pools_lock:
                    pools.append(sessions.pool)
            with sessions.pool.lock:
                return self._execute(job, sessions.pool, reclaim_idle)

        store = None
        try:
            if artifacts is not None:
                artifacts.mkdir(parents=True, exist_ok=True)
                store = Store(artifacts / "attempts.sqlite")
            with closing(
                bounded_map(execute, checked(), self.admission.capacity)
            ) as results:
                yield from self._persist(results, artifacts, store)
        finally:
            errors = []
            for pool in pools:
                try:
                    pool.close()
                except Exception as exc:  # noqa: BLE001 - clean all executor tables
                    errors.append(str(exc))
            if store is not None:
                store.db.close()
            if errors:
                from .local_runner import CleanupError

                raise CleanupError("; ".join(errors))

    def _persist(
        self,
        results: Iterator[MatchExecution],
        artifacts: Path | None,
        store: Store | None,
    ) -> Iterator[MatchExecution]:
        for execution in results:
            if store is not None:
                store.record_attempt(execution.game_id)
                if execution.result is None:
                    store.record_attempt(execution.game_id, "infra-failed")
                else:
                    result = execution.result
                    payload: dict[str, Any] = organizer_trace(result.state)
                    payload.update(
                        fallbacks=result.fallbacks,
                        faults=result.faults,
                        latencies=result.latencies,
                    )
                    path = artifacts / f"{execution.game_id}.json"
                    atomic_write_json(path, payload)
                    store.accept_result(
                        execution.game_id, result.state.outcome.to_dict(), str(path)
                    )
            yield execution
