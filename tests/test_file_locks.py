"""Host locks must share profiles and serialize slots on Windows and POSIX."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from triad_bluff.file_locks import fcntl
from triad_bluff.host_slots import HostSlots

ROOT = Path(__file__).resolve().parents[1]


def test_shared_profiles_and_exclusive_slot_release(tmp_path):
    first = HostSlots(tmp_path, {"capacity": 1})
    second = HostSlots(tmp_path, {"capacity": 1})
    try:
        slot = first.acquire("match", 1, 0)
        assert slot is not None
        assert second.acquire("match", 1, 0) is None
        slot.close()
        replacement = second.acquire("match", 1, 0)
        assert replacement is not None
        replacement.close()
        with pytest.raises(ValueError, match="different host admission profile"):
            HostSlots(tmp_path, {"capacity": 2})
    finally:
        second.close()
        first.close()


def test_lock_excludes_another_process_and_close_releases(tmp_path):
    path = tmp_path / "test.lock"
    with path.open("a+") as owner:
        fcntl.flock(owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
        code = """import sys
from triad_bluff.file_locks import fcntl
with open(sys.argv[1], 'a+') as f:
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        sys.exit(0)
    sys.exit(1)
"""
        result = subprocess.run(
            [sys.executable, "-c", code, str(path)],
            env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
            timeout=10,
            check=False,
        )
        assert result.returncode == 0
    with path.open("a+") as successor:
        fcntl.flock(successor, fcntl.LOCK_EX | fcntl.LOCK_NB)
