"""Fail closed if this rehearsal's independent GPU watchdog stops reporting."""

import json
import math
import os
import signal
import subprocess
import time
from pathlib import Path


def read_status(output):
    """Readers can briefly lose access to an atomically replaced Windows file."""
    try:
        status = json.loads((output / 'run-status.json').read_text())
        if isinstance(status, dict) and status.get('status') in {
            'running', 'completed', 'failed', 'aborted'
        } and type(status.get('pid')) is int:
            return status
    except (OSError, ValueError):
        pass
    return None


def latest_heartbeat(output, previous, now):
    """Only complete records advance the deadline; partial writes never reset it."""
    try:
        text = (output / 'gpu-watchdog.jsonl').read_text()
    except OSError:
        return previous
    for line in reversed(text.splitlines(keepends=True)):
        if not line.endswith('\n'):
            continue
        try:
            record = json.loads(line)
            stamp = record.get('timestamp') if isinstance(record, dict) else None
            if type(stamp) in (int, float) and math.isfinite(stamp) and stamp <= now:
                return max(previous, stamp)
        except ValueError:
            continue
    return previous


def abort_run(output, status, reason):
    """Record the abort and attempt cleanup, then terminate even if Docker fails."""
    status = {**status, 'status': 'aborted', 'finished': time.time(), 'error': reason}
    try:
        # Each process has its own temporary file, preventing partial status reads.
        temporary = output / f'.run-status-{os.getpid()}.tmp'
        temporary.write_text(json.dumps(status, indent=2))
        os.replace(temporary, output / 'run-status.json')
        print(reason, flush=True)
        remaining = subprocess.run(
            ['docker', 'ps', '-q', '--filter', 'name=triad-bluff-'],
            capture_output=True, text=True, timeout=15, check=False,
        )
        if remaining.stdout.strip():
            subprocess.run(['docker', 'rm', '-f', *remaining.stdout.split()],
                           timeout=30, check=False)
    finally:
        try:
            os.kill(status['pid'], signal.SIGTERM)
        except ProcessLookupError:
            pass


def supervise_guards(output, guards, stop, status):
    """A crashed safety process must not silently leave the rehearsal running."""
    while not stop.wait(0.5):
        current = read_status(output)
        if current is not None and current['status'] != 'running':
            return
        if any(guard.poll() is not None for guard in guards):
            abort_run(output, status, 'GPU safety watchdog process exited unexpectedly')
            return


def main():
    root = Path(__file__).resolve().parents[1]
    output = Path(os.environ.get('BLUFF_LOAD_OUTPUT', root / 'evaluation/load-20-teams-100-games'))
    if os.name == 'nt':
        os.environ['PATH'] = str(Path(os.environ['LOCALAPPDATA']) / 'Programs/DockerDesktop/resources/bin') + os.pathsep + os.environ['PATH']
    last_heartbeat = last_status = time.time()
    status = None
    while True:
        now = time.time()
        current = read_status(output)
        if current is not None:
            status = current
            last_status = now
            if status['status'] != 'running':
                return
        last_heartbeat = latest_heartbeat(output, last_heartbeat, now)
        if now - min(last_heartbeat, last_status) > 12:
            if status is None:
                raise RuntimeError('Rehearsal status never became readable')
            abort_run(output, status, 'GPU safety watchdog heartbeat or status expired')
            return
        time.sleep(2)


if __name__ == '__main__':
    main()
