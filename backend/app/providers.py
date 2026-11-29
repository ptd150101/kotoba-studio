"""Allowlisted local provider diagnostics and installs for the Windows desktop server."""
from __future__ import annotations

import importlib.util
import importlib
from importlib.metadata import PackageNotFoundError, version
import os
import shutil
import subprocess
import sys
import threading
import uuid
from pathlib import Path
from urllib.request import urlopen
from .hf_credentials import get_token

SPECS = {
    'firered': dict(group='vad', name='FireRed VAD', packages=['fireredvad', 'huggingface_hub'], modules=['fireredvad', 'huggingface_hub'], repo='FireRedTeam/FireRedVAD', pattern='VAD/*', weight='VAD/model.pth.tar'),
    'silero': dict(group='vad', name='Silero VAD', packages=['silero-vad'], modules=['silero_vad']),
    'webrtc': dict(group='vad', name='WebRTC VAD', packages=['webrtcvad-wheels'], modules=['webrtcvad']),
    'nemotron': dict(group='diarization', name='Nemotron 3', packages=['transformers', 'accelerate', 'huggingface_hub'], modules=['transformers', 'accelerate', 'huggingface_hub'], repo='nvidia/Nemotron-3-Diarization', pattern='config.json,processor_config.json,model.safetensors', weight='model.safetensors'),
    'pyannote': dict(group='diarization', name='pyannote Community-1', packages=['pyannote.audio', 'huggingface_hub'], modules=['pyannote.audio', 'huggingface_hub'], repo='pyannote/speaker-diarization-community-1', gated=True),
    'ruby': dict(group='asr', name='Ruby-ASR 1.7B', packages=['qwen-asr', 'huggingface_hub'], modules=['qwen_asr', 'huggingface_hub'], repo='hshispeech/Ruby-ASR-1.7B', pattern='subtitle/*,verbatim/*'),
    'qwen-aligner': dict(group='alignment', name='Qwen3 Forced Aligner', packages=['qwen-asr', 'huggingface_hub'], modules=['qwen_asr', 'huggingface_hub'], repo='Qwen/Qwen3-ForcedAligner-0.6B'),
    'hy-mt3': dict(group='translation', name='Hy-MT3 Q8_0', packages=['huggingface_hub'], modules=['huggingface_hub'], repo='tencent/Hy-MT3-1.8B-GGUF', pattern='Hy-MT3-1.8B-Q8_0.gguf', service=True),
}
JOBS: dict[str, dict] = {}
LOCK = threading.Lock()

def model_path(root: Path, identifier: str) -> Path:
    return root / 'models' / identifier

def status(root: Path, identifier: str) -> dict:
    spec = SPECS[identifier]
    missing = [module for module in spec['modules'] if not _has_module(module)]
    weights = True
    if spec.get('repo'):
        directory = model_path(root, identifier)
        weights = (directory / spec['weight']).is_file() if spec.get('weight') else directory.exists() and any(p.suffix in ('.safetensors', '.bin', '.pt', '.gguf') for p in directory.rglob('*') if p.is_file())
    token = bool(get_token())
    service = True
    if spec.get('service'):
        try:
            with urlopen(os.environ.get('KOTOBA_TRANSLATION_URL', 'http://127.0.0.1:8081/v1/chat/completions').replace('/chat/completions', '/models'), timeout=1.5) as response:
                service = response.status == 200
        except Exception:
            service = False
        fallback = model_path(root, 'hy-transformers')
        if fallback.exists() and any(p.suffix == '.safetensors' for p in fallback.rglob('*') if p.is_file()):
            service = True
    incompatible = False
    if identifier == 'nemotron':
        try:
            incompatible = int(version('transformers').split('.', 1)[0]) < 5
        except (PackageNotFoundError, ValueError):
            pass
    reason = 'access' if spec.get('gated') and not token else 'package' if missing else 'model' if not weights else 'incompatible' if incompatible else 'service' if not service else 'ready'
    return {'id': identifier, 'group': spec['group'], 'name': spec['name'], 'state': reason,
            'installed': reason == 'ready', 'can_install': reason in ('package', 'model'),
            'missing_modules': missing, 'model_downloaded': bool(weights), 'gated': bool(spec.get('gated'))}

def _has_module(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False

def start_install(root: Path, identifier: str) -> dict:
    if identifier not in SPECS:
        raise KeyError(identifier)
    with LOCK:
        if any(j['provider'] == identifier and j['state'] == 'running' for j in JOBS.values()):
            raise RuntimeError('Installation already in progress')
        job = {'id': str(uuid.uuid4()), 'provider': identifier, 'state': 'running', 'step': 'preparing', 'error': ''}
        JOBS[job['id']] = job
    threading.Thread(target=_install, args=(root, identifier, job), daemon=True).start()
    return job.copy()

def _install(root: Path, identifier: str, job: dict) -> None:
    spec = SPECS[identifier]
    try:
        missing = [p for p, m in zip(spec['packages'], spec['modules']) if not _has_module(m)]
        if missing:
            job['step'] = 'packages'
            uv = shutil.which('uv')
            cmd = ([uv, 'pip', 'install', '--python', sys.executable] if uv else [sys.executable, '-m', 'pip', 'install']) + missing
            done = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
            if done.returncode:
                raise RuntimeError((done.stderr or done.stdout)[-1200:])
            importlib.invalidate_caches()
        if spec.get('repo'):
            job['step'] = 'model'
            from huggingface_hub import snapshot_download
            options = {'repo_id': spec['repo'], 'local_dir': str(model_path(root, identifier)), 'token': get_token()}
            if spec.get('pattern'):
                options['allow_patterns'] = spec['pattern'].split(',')
            snapshot_download(**options)
        state = status(root, identifier)['state']
        if state not in ('ready', 'incompatible', 'access', 'service'):
            raise RuntimeError(f'Installation finished but {identifier} is still missing required files or packages ({state}).')
        job['step'] = 'complete'
        job['state'] = 'done'
    except Exception as exc:
        job['state'] = 'failed'
        job['error'] = str(exc)[-1200:]
