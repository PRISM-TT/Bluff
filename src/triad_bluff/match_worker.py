"""One-match adapter around the local protocol runner."""

from __future__ import annotations

import uuid

from .engine import GameConfig
from .local_runner import RunnerResult, run_commands
from .resources import HostAdmission, ResourceLimits
from .submissions import docker_available, docker_run_command, resolve_backend


def run_match(
    commands: dict[int, list[str] | str],
    seed: int,
    config: GameConfig | None = None,
    timeout: float = 5.0,
    game_id: str = "match",
    backend: str = "local",
    trusted_development: bool = False,
    gpu: bool = False,
    admission: HostAdmission | None = None,
) -> RunnerResult:
    if set(commands) != {0, 1, 2, 3}:
        raise ValueError("commands must provide all four seats")
    resolve_backend(backend, trusted_development)
    if backend == "docker":
        if not all(isinstance(image, str) for image in commands.values()):
            raise TypeError(
                "Docker backend expects one frozen image reference per seat"
            )
        return run_docker_match(
            {seat: image for seat, image in commands.items() if isinstance(image, str)},
            seed,
            config,
            timeout,
            game_id,
            gpu,
            admission,
        )
    if not all(isinstance(command, list) for command in commands.values()):
        raise TypeError("local backend expects argv arrays")
    return run_commands(
        {
            seat: command
            for seat, command in commands.items()
            if isinstance(command, list)
        },
        seed,
        config,
        timeout=timeout,
        game_id=game_id,
        admission=admission,
    )


def run_docker_match(
    images: dict[int, str],
    seed: int,
    config: GameConfig | None = None,
    timeout: float = 5.0,
    game_id: str = "match",
    gpu: bool = False,
    admission: HostAdmission | None = None,
) -> RunnerResult:
    """Run four frozen image digests through the hardened Docker boundary."""
    if set(images) != {0, 1, 2, 3}:
        raise ValueError("images must provide all four seats")
    if not docker_available():
        raise RuntimeError("Docker is required for official evaluation")
    execution_id = uuid.uuid4().hex
    commands = {
        seat: docker_run_command(image, seat, ResourceLimits(), gpu, execution_id)
        for seat, image in images.items()
    }
    return run_commands(
        commands, seed, config, timeout=timeout, game_id=game_id, admission=admission
    )


def official_container_argv(image: str, seat: int, gpu: bool = False) -> list[str]:
    return docker_run_command(image, seat, ResourceLimits(), gpu)
