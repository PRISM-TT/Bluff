"""Docker-first match execution with per-image resource reservations."""

import time

from .engine import GameConfig
from .local_runner import CleanupError, run_commands
from .resources import ResourceLimits
from .submissions import (
    ImageSubmission,
    docker_available,
    docker_run_command,
    inspect_image,
    resolve_backend,
)


def run_match(
    commands,
    seed=None,
    config=None,
    timeout=5.0,
    game_id="match",
    backend="local",
    trusted_development=False,
    gpu=False,
    admission=None,
    resource_pool=None,
    **kwargs,
):
    config = config or GameConfig()
    if set(commands) != set(range(config.players)):
        raise ValueError("commands must provide every configured seat")
    resolve_backend(backend, trusted_development)
    if backend == "docker":
        return run_docker_match(
            commands,
            seed,
            config,
            timeout,
            game_id,
            resource_pool=resource_pool,
            admission=admission,
            **kwargs,
        )
    if not all(isinstance(cmd, list) and cmd for cmd in commands.values()):
        raise TypeError("local backend requires argv arrays")
    return run_commands(
        commands,
        seed,
        config,
        timeout=timeout,
        game_id=game_id,
        admission=admission,
        **kwargs,
    )


def run_docker_match(
    images,
    seed=None,
    config=None,
    timeout=5.0,
    game_id="match",
    resource_pool=None,
    policy=None,
    allocation_timeout=600.0,
    **kwargs,
):
    config = config or GameConfig()
    if set(images) != set(range(config.players)):
        raise ValueError("images must provide every configured seat")
    if not docker_available():
        raise RuntimeError("Docker is required for official evaluation")
    if resource_pool is None:
        raise ValueError("official execution requires a shared host ResourcePool")
    submissions = {
        seat: value
        if isinstance(value, ImageSubmission)
        else inspect_image(value, policy)
        for seat, value in images.items()
    }
    requirements = [submissions[s].limits for s in range(config.players)]
    deadline = time.monotonic() + allocation_timeout
    lease = resource_pool.acquire(requirements)
    while lease is None:
        if time.monotonic() >= deadline:
            raise TimeoutError("host resource allocation deadline exceeded")
        time.sleep(0.05)
        lease = resource_pool.acquire(requirements)
    token, devices = lease
    cleaned = True
    try:
        commands = {
            seat: docker_run_command(
                item.image,
                seat,
                item.limits,
                gpu=bool(item.limits.gpu_bytes),
                gpu_device=devices[seat],
            )
            for seat, item in submissions.items()
        }
        return run_commands(
            commands, seed, config, timeout=timeout, game_id=game_id, **kwargs
        )
    except CleanupError:
        cleaned = False
        raise
    finally:
        if cleaned:
            resource_pool.release(token)


def official_container_argv(image, seat, gpu=False, gpu_device=None):
    return docker_run_command(image, seat, ResourceLimits(), gpu, gpu_device)
