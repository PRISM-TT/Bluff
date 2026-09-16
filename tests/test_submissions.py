from __future__ import annotations

import pytest

from triad_bluff.match_worker import official_container_argv
from triad_bluff.resources import ResourceLimits
from triad_bluff.submissions import docker_run_command, resolve_backend


def test_local_backend_requires_explicit_trusted_development():
    with pytest.raises(RuntimeError, match="trusted-development"):
        resolve_backend("local")
    assert resolve_backend("local", trusted_development=True) == "local"


def test_docker_command_has_isolation_flags():
    command = docker_run_command("team:image@sha256:abc", 2, ResourceLimits(), gpu=True)
    assert command[:3] == ["docker", "run", "--rm"]
    for flag in ("--network=none", "--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges", "--user"):
        assert flag in command
    assert "--gpus" in command
    assert official_container_argv("image", 0)[-1] == "image"
