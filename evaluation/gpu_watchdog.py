"""Abort this rehearsal at 80 C, GPU telemetry failure, or GPU runner errors."""
import json
import os
import signal
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = Path(os.environ.get('BLUFF_LOAD_OUTPUT', ROOT / 'evaluation/load-20-teams-100-games'))
CONSOLE = Path(os.environ.get('BLUFF_LOAD_CONSOLE', ROOT / 'evaluation/load-20-team-console.log'))
os.environ['PATH'] = str(Path(os.environ['LOCALAPPDATA']) / 'Programs/DockerDesktop/resources/bin') + os.pathsep + os.environ['PATH']


def main():
    with (OUTPUT / 'gpu-watchdog.jsonl').open('a', encoding='utf-8') as stream:
        while True:
            status = json.loads((OUTPUT / 'run-status.json').read_text())
            if status['status'] != 'running':
                return
            try:
                result = subprocess.run(['nvidia-smi', '--query-gpu=temperature.gpu,utilization.gpu,power.draw',
                                         '--format=csv,noheader,nounits'], capture_output=True, text=True, timeout=10, check=False)
            except (subprocess.TimeoutExpired, OSError) as exc:
                result = subprocess.CompletedProcess([], 1, stdout='', stderr=f'GPU telemetry failed: {exc}')
            reason = None
            if result.returncode:
                reason = 'GPU telemetry failed: ' + result.stderr.strip()
                temperature = None
            else:
                try:
                    temperature = float(result.stdout.split(',')[0].strip())
                    if temperature >= 80:
                        reason = f'GPU temperature reached {temperature} C (cutoff 80 C)'
                except ValueError:
                    reason = 'GPU temperature telemetry is invalid'
                    temperature = None
            log = CONSOLE.read_text(errors='replace') if CONSOLE.exists() else ''
            if any(marker in log.lower() for marker in ('cuda error', 'device-side assert', 'gpu has fallen off', 'driver shutting down')):
                reason = 'GPU/driver error detected in runtime output'
            stream.write(json.dumps({'timestamp': time.time(), 'temperature_c': temperature,
                                     'gpu': result.stdout.strip(), 'abort_reason': reason})+'\n')
            stream.flush()
            if reason:
                try:
                    os.kill(status['pid'], signal.SIGTERM)
                except ProcessLookupError:
                    pass
                remaining = subprocess.run(['docker', 'ps', '-q', '--filter', 'name=triad-bluff-'],
                                           capture_output=True, text=True, timeout=15, check=False)
                ids = remaining.stdout.split()
                if ids:
                    subprocess.run(['docker', 'rm', '-f', *ids], timeout=30, check=False)
                status.update(status='aborted', finished=time.time(), error=reason)
                (OUTPUT/'run-status.json').write_text(json.dumps(status, indent=2))
                print(reason, flush=True)
                return
            time.sleep(2)


if __name__ == '__main__':
    main()
