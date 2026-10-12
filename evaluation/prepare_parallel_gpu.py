"""Build/pin a CUDA fixture for the Windows eight-agent concurrency rehearsal."""
import json
import os
import subprocess
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = Path(os.environ.get('BLUFF_LOAD_OUTPUT', ROOT / 'evaluation/gpu-parallel-12-teams-5-games'))
OUT.mkdir(parents=True, exist_ok=True)
os.environ['PATH'] = str(Path(os.environ['LOCALAPPDATA'])/'Programs/DockerDesktop/resources/bin')+os.pathsep+os.environ['PATH']


def cmd(*args):
    result = subprocess.run(['docker', *args], text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, check=False)
    if result.returncode:
        print(result.stdout, flush=True)
        result.check_returncode()
    return result.stdout.strip()


def main():
    if (OUT/'round/private-plan.json').exists():
        raise RuntimeError('Use a fresh BLUFF_LOAD_OUTPUT directory; this round is already frozen')
    source = json.loads((ROOT/'examples/event.json').read_text())
    old = os.environ.get('BLUFF_CUDA_BASE_IMAGE')
    info = json.loads(cmd('info', '--format', '{{json .}}'))
    if info['NCPU'] < 8 or info['MemTotal'] < 7*1024**3:
        raise RuntimeError('This fixture needs at least eight Docker CPUs and seven GiB Docker RAM')
    gpu = subprocess.check_output(['nvidia-smi', '--query-gpu=uuid,memory.total',
                                   '--format=csv,noheader,nounits'], text=True).splitlines()[0]
    device, mib = gpu.split(',')
    gpu_bytes = int(float(mib.strip())*1024**2)
    if gpu_bytes*0.8 < 8*536870912:
        raise RuntimeError('Eight declared GPU budgets do not fit 80% of this GPU')
    source['host']['gpu_devices'] = {device.strip(): gpu_bytes}
    source['agent_policy'].update(cpu=1, ram_bytes=805306368, scratch_bytes=134217728,
                                  gpu_bytes=536870912, startup_seconds=90)
    name = 'bluff-gpu-verification-registry-' + uuid.uuid4().hex[:10]
    dockerfile = OUT / 'Dockerfile.cached-verification'
    if old:
        cmd('tag', old, 'bluff-cuda-cached:verification')
        dockerfile.write_text('''FROM bluff-cuda-cached:verification
USER root
COPY src/ /app/src/
LABEL org.triad-bluff.ram-bytes="805306368" org.triad-bluff.gpu-bytes="536870912"
USER 10000:10000
''')
    cmd('run', '-d', '--name', name, '-p', '0:5000', 'registry:2')
    try:
        port = cmd('port', name, '5000/tcp').split(':')[-1]
        tag = f'127.0.0.1:{port}/bluff-ml-shared:verification'
        if old:
            args = ['--network=none', '-f', str(dockerfile)]
        else:
            args = ['--build-arg', 'AGENT_RAM_BYTES=805306368',
                    '--build-arg', 'AGENT_GPU_BYTES=536870912']
        print(cmd('build', *args, '-t', tag,
                  str(ROOT.parent/'BluffSDK-agents/agents/bluff-ml-agent')), flush=True)
        print(cmd('push', tag), flush=True)
        image = json.loads(cmd('image', 'inspect', tag))[0]
        reference = next(d for d in image['RepoDigests'] if d.startswith(f'127.0.0.1:{port}/bluff-ml-shared@'))
        manifest = {**source, 'appearances': 5, 'workers': 2,
                    'teams': [{'team': f'team#{i}', 'image': reference} for i in range(1, 13)]}
        manifest['host'].update(cpu=8, ram_bytes=6*1024**3, scratch_bytes=2*1024**3,
                                gpu_mode='shared', gpu_max_agents_per_device=8,
                                gpu_memory_fraction=0.8, lock_dir=str(OUT/'host-resources'))
        (OUT/'event.json').write_text(json.dumps(manifest, indent=2))
        (OUT/'image.json').write_text(json.dumps({'reference': reference, 'image_id': image['Id'],
            'labels': image['Config']['Labels'], 'base_image': old,
            'method': ('cached CUDA base and weights; updated participant source' if old else
                       'ML Dockerfile build with CPU training') + '; local registry only'}, indent=2))
        print(reference, flush=True)
    finally:
        cmd('rm', '-f', '-v', name)


if __name__ == '__main__':
    main()
