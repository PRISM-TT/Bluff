"""Fail closed if this rehearsal's independent GPU watchdog stops reporting."""
import json
import os
import signal
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = Path(os.environ.get('BLUFF_LOAD_OUTPUT', ROOT/'evaluation/load-20-teams-100-games'))
os.environ['PATH'] = str(Path(os.environ['LOCALAPPDATA'])/'Programs/DockerDesktop/resources/bin')+os.pathsep+os.environ['PATH']

started = time.time()
while True:
    status = json.loads((OUTPUT/'run-status.json').read_text())
    if status['status'] != 'running':
        break
    lines = (OUTPUT/'gpu-watchdog.jsonl').read_text().splitlines() if (OUTPUT/'gpu-watchdog.jsonl').exists() else []
    latest = json.loads(lines[-1]) if lines else {'timestamp': started}
    if time.time()-latest['timestamp'] > 12:
        try:
            os.kill(status['pid'], signal.SIGTERM)
        except ProcessLookupError:
            pass
        remaining = subprocess.run(['docker','ps','-q','--filter','name=triad-bluff-'],
                                   capture_output=True,text=True,timeout=15,check=False)
        if remaining.stdout.strip():
            subprocess.run(['docker','rm','-f',*remaining.stdout.split()],timeout=30,check=False)
        status.update(status='aborted',finished=time.time(),error='GPU safety watchdog heartbeat expired')
        (OUTPUT/'run-status.json').write_text(json.dumps(status,indent=2))
        print(status['error'],flush=True)
        break
    time.sleep(2)
