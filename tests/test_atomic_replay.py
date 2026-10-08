"""Transient Windows interference must not lose accepted games or lease journals."""

import json

import pytest
from triad_bluff import replay


def blocked():
    error = PermissionError("file temporarily opened without delete sharing")
    error.winerror = 32
    return error


def test_transient_windows_denial_keeps_old_file_until_atomic_success(
    tmp_path, monkeypatch
):
    destination = tmp_path / "result.json"
    destination.write_text('{"old": true}')
    real_replace = replay.os.replace
    calls = []

    def replace(source, target):
        calls.append(source)
        if len(calls) <= 2:
            assert json.loads(destination.read_text()) == {"old": True}
            raise blocked()
        real_replace(source, target)

    monkeypatch.setattr(replay, "_WINDOWS", True)
    monkeypatch.setattr(replay.os, "replace", replace)
    monkeypatch.setattr(replay.time, "sleep", lambda seconds: None)
    replay.atomic_write_json(destination, {"accepted": True})
    assert len(calls) == 3
    assert json.loads(destination.read_text()) == {"accepted": True}


def test_persistent_windows_denial_has_bounded_retries(tmp_path, monkeypatch):
    calls = []

    def replace(source, target):
        calls.append(source)
        raise blocked()

    monkeypatch.setattr(replay, "_WINDOWS", True)
    monkeypatch.setattr(replay.os, "replace", replace)
    monkeypatch.setattr(replay.time, "sleep", lambda seconds: None)
    with pytest.raises(PermissionError):
        replay.atomic_write_json(tmp_path / "result.json", {"accepted": True})
    assert len(calls) == 11


def test_posix_denial_propagates_immediately(tmp_path, monkeypatch):
    monkeypatch.setattr(replay, "_WINDOWS", False)

    def replace(source, target):
        raise blocked()

    def sleep(seconds):
        pytest.fail("POSIX permission failures must not be retried")

    monkeypatch.setattr(replay.os, "replace", replace)
    monkeypatch.setattr(replay.time, "sleep", sleep)
    with pytest.raises(PermissionError):
        replay.atomic_write_json(tmp_path / "result.json", {"accepted": True})
