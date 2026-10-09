"""The rehearsal remains guarded through partial writes and guard failures."""

import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

SPEC = importlib.util.spec_from_file_location(
    'watchdog_health', Path(__file__).resolve().parents[1] / 'evaluation/watchdog_health.py'
)
health = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(health)


def test_partial_heartbeat_preserves_last_complete_record(tmp_path):
    log = tmp_path / 'gpu-watchdog.jsonl'
    log.write_text('{"timestamp": 100}\n{"timestamp":')
    assert health.latest_heartbeat(tmp_path, 90, 105) == 100
    log.write_text('{"timestamp": 100}\n{"timestamp": 106}\n')
    assert health.latest_heartbeat(tmp_path, 100, 107) == 106


@pytest.mark.parametrize('content', [
    '{"timestamp":', '{"timestamp": 110}', 'invalid\n',
    '{"timestamp": NaN}\n', '{"timestamp": 9999}\n',
])
def test_invalid_or_unfinished_heartbeat_does_not_extend_deadline(tmp_path, content):
    (tmp_path / 'gpu-watchdog.jsonl').write_text(content)
    assert health.latest_heartbeat(tmp_path, 100, 110) == 100


def test_partial_status_can_recover(tmp_path):
    path = tmp_path / 'run-status.json'
    path.write_text('{"status":')
    assert health.read_status(tmp_path) is None
    status = {'status': 'running', 'pid': 123}
    path.write_text(json.dumps(status))
    assert health.read_status(tmp_path) == status


def test_stalled_partial_heartbeat_still_aborts(tmp_path, monkeypatch):
    status = {'status': 'running', 'pid': 123}
    (tmp_path / 'run-status.json').write_text(json.dumps(status))
    (tmp_path / 'gpu-watchdog.jsonl').write_text('{"timestamp":')
    times = iter([100, 100, 113])
    monkeypatch.setattr(health.time, 'time', lambda: next(times))
    monkeypatch.setattr(health.time, 'sleep', lambda _: None)
    monkeypatch.setenv('BLUFF_LOAD_OUTPUT', str(tmp_path))
    aborted = []
    monkeypatch.setattr(health, 'abort_run', lambda *args: aborted.append(args))
    health.main()
    assert len(aborted) == 1 and aborted[0][1] == status


def test_guard_exit_triggers_abort(tmp_path, monkeypatch):
    aborted = []
    monkeypatch.setattr(health, 'abort_run', lambda *args: aborted.append(args))
    health.supervise_guards(tmp_path, [SimpleNamespace(poll=lambda: 1)],
                            SimpleNamespace(wait=lambda _: False), {'pid': 123})
    assert len(aborted) == 1


def test_guard_exit_after_completion_is_normal(tmp_path, monkeypatch):
    (tmp_path / 'run-status.json').write_text(json.dumps({'status': 'completed', 'pid': 123}))
    monkeypatch.setattr(health, 'abort_run', lambda *args: pytest.fail('completed run aborted'))
    health.supervise_guards(tmp_path, [SimpleNamespace(poll=lambda: 0)],
                            SimpleNamespace(wait=lambda _: False), {'pid': 123})


def test_docker_cleanup_failure_still_terminates_runner(tmp_path, monkeypatch):
    killed = []
    def unavailable(*args, **kwargs):
        raise OSError('Docker unavailable')
    monkeypatch.setattr(health.subprocess, 'run', unavailable)
    monkeypatch.setattr(health.os, 'kill', lambda *args: killed.append(args))
    with pytest.raises(OSError, match='Docker unavailable'):
        health.abort_run(tmp_path, {'pid': 123, 'status': 'running'}, 'guard failed')
    assert killed == [(123, health.signal.SIGTERM)]
    assert json.loads((tmp_path / 'run-status.json').read_text())['status'] == 'aborted'
