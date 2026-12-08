"""Allowlisted local provider diagnostics and installs for the Windows desktop server."""
from __future__ import annotations

import fnmatch
import importlib.util
import importlib
import os
import shutil
import subprocess
import sys
import threading
import time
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
    'vieneu': dict(group='narration', name='VieNeu-TTS v3 Turbo (CPU)', packages=['vieneu>=3.8,<4'], modules=['vieneu']),
    'dialogue-separator': dict(group='narration', name='DBS-TIGER DnR',
        packages=['dbs @ https://github.com/JusperLee/Dynamic-Band-Splitting/archive/ff526463a58ee0278e7bd05c4b8bce112b743e34.zip'],
        modules=['dbs'], repo='JusperLee/DBS-TIGER-DnR', pattern='config.json,model.safetensors', weight='model.safetensors'),
    'dbs-bsrnn': dict(group='narration', name='DBS-BSRNN DnR',
        packages=['dbs @ https://github.com/JusperLee/Dynamic-Band-Splitting/archive/ff526463a58ee0278e7bd05c4b8bce112b743e34.zip'],
        modules=['dbs'], repo='JusperLee/DBS-BSRNN-DnR', pattern='config.json,model.safetensors', weight='model.safetensors'),
    'bandit-v2': dict(group='narration', name='BandIt v2 Multi',
        packages=['bandit-infer @ https://github.com/openmirlab/bandit-infer/archive/96ea0ec12aeb444f379c2f5145fb8ee58b58cf19.zip'],
        modules=['bandit_infer']),
}
JOBS: dict[str, dict] = {}
LOCK = threading.Lock()
VIENEU_FILES = {
    'pnnbao-ump/VieNeu-TTS-v3-Turbo': [
        'onnx_update/' + name for name in (
            'vieneu_prefill.onnx', 'vieneu_decode_step.onnx', 'vieneu_acoustic_cached.onnx',
            'vieneu_backbone_shared.data', 'vieneu_v3_heads.npz', 'config.json', 'tokenizer.json')
    ],
    'OpenMOSS-Team/MOSS-Audio-Tokenizer-Nano-ONNX': [
        'moss_audio_tokenizer_decode_full.onnx', 'moss_audio_tokenizer_decode_shared.data',
        'moss_audio_tokenizer_decode_step.onnx', 'codec_browser_onnx_meta.json',
        'moss_audio_tokenizer_encode.onnx', 'moss_audio_tokenizer_encode.data',
    ],
}

def vieneu_model_ready() -> bool:
    try:
        from huggingface_hub import try_to_load_from_cache
        return all(isinstance(try_to_load_from_cache(repo, filename), str)
                   for repo, files in VIENEU_FILES.items() for filename in files)
    except (ImportError, OSError):
        return False

def model_path(root: Path, identifier: str) -> Path:
    return root / 'models' / identifier

def nemotron_runtime(root: Path) -> Path:
    # An isolated Transformers 5 layer, loaded only in the diarization subprocess.
    return root / 'tools' / 'nemotron-runtime'

def nemotron_runtime_ready(root: Path) -> bool:
    return (nemotron_runtime(root) / '.kotoba-ready').is_file()

def status(root: Path, identifier: str) -> dict:
    spec = SPECS[identifier]
    missing = [module for module in spec['modules'] if not _has_module(module)]
    weights = (vieneu_model_ready() and (model_path(root, 'vieneu') / '.ready').is_file()) if identifier == 'vieneu' else True
    if spec.get('repo'):
        directory = model_path(root, identifier)
        weights = (directory / spec['weight']).is_file() if spec.get('weight') else directory.exists() and any(p.suffix in ('.safetensors', '.bin', '.pt', '.gguf') for p in directory.rglob('*') if p.is_file())
        if identifier in ('dialogue-separator', 'dbs-bsrnn'):
            weights = weights and (directory / '.ready').is_file()
    if identifier == 'bandit-v2':
        weights = (model_path(root, identifier) / '.ready').is_file() and (model_path(root, identifier) / 'checkpoint-multi.ckpt').is_file()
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
    runtime_missing = identifier == 'nemotron' and not nemotron_runtime_ready(root)
    reason = 'access' if spec.get('gated') and not token else 'package' if missing else 'model' if not weights else 'runtime' if runtime_missing else 'service' if not service else 'ready'
    return {'id': identifier, 'group': spec['group'], 'name': spec['name'], 'state': reason,
            'installed': reason == 'ready', 'can_install': reason in ('package', 'model', 'runtime'),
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
        job = {'id': str(uuid.uuid4()), 'provider': identifier, 'state': 'running', 'step': 'preparing', 'progress': None, 'completed_bytes': 0, 'total_bytes': 0, 'error': ''}
        JOBS[job['id']] = job
    threading.Thread(target=_install, args=(root, identifier, job), daemon=True).start()
    return job.copy()

def _install(root: Path, identifier: str, job: dict) -> None:
    spec = SPECS[identifier]
    try:
        if identifier == 'nemotron' and not nemotron_runtime_ready(root):
            job['step'] = 'runtime'
            uv = shutil.which('uv')
            if not uv:
                raise RuntimeError('uv is required to install the Nemotron runtime.')
            target = nemotron_runtime(root)
            target.mkdir(parents=True, exist_ok=True)
            done = subprocess.run([uv, 'pip', 'install', '--target', str(target),
                                   '--reinstall', '--python', sys.executable, 'transformers>=5.24,<6'],
                                  capture_output=True, text=True, timeout=1800)
            if done.returncode:
                raise RuntimeError((done.stderr or done.stdout)[-1200:])
            (target / '.kotoba-ready').write_text('transformers>=5.24,<6\n', encoding='utf-8')
        missing = [p for p, m in zip(spec['packages'], spec['modules']) if not _has_module(m)]
        if missing:
            job['step'] = 'packages'
            uv = shutil.which('uv')
            cmd = ([uv, 'pip', 'install', '--python', sys.executable] if uv else [sys.executable, '-m', 'pip', 'install']) + missing
            done = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
            if done.returncode:
                raise RuntimeError((done.stderr or done.stdout)[-1200:])
            importlib.invalidate_caches()
        if identifier == 'vieneu' and not vieneu_model_ready():
            job['step'] = 'model'
            _download_vieneu(job)
        if identifier == 'vieneu':
            job['step'] = 'verifying'
            verified = subprocess.run([sys.executable, '-c',
                'from vieneu import Vieneu; Vieneu(backend="onnx")'],
                capture_output=True, text=True, timeout=300,
                env={**os.environ, 'HF_HUB_OFFLINE': '1'})
            if verified.returncode:
                raise RuntimeError('VieNeu model could not load offline: ' + (verified.stderr or verified.stdout)[-1000:])
            marker = model_path(root, 'vieneu') / '.ready'
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.write_text('ONNX model verified offline\n', encoding='utf-8')
        if spec.get('repo'):
            downloaded = ((model_path(root, identifier) / spec['weight']).is_file()
                          if identifier in ('dialogue-separator', 'dbs-bsrnn') else status(root, identifier)['model_downloaded'])
            if not downloaded:
                job['step'] = 'model'
                _download_model(root, identifier, job)
        if identifier in ('dialogue-separator', 'dbs-bsrnn'):
            job['step'] = 'verifying'
            class_name = 'DBSTIGER' if identifier == 'dialogue-separator' else 'DBSBSRNN'
            verified = subprocess.run([sys.executable, '-c',
                f'from dbs.models import {class_name}; import sys; {class_name}.from_pretrained(sys.argv[1]).eval()',
                str(model_path(root, identifier))], capture_output=True, text=True, timeout=180,
                env={**os.environ, 'HF_HUB_OFFLINE': '1'})
            if verified.returncode:
                raise RuntimeError('Dialogue model could not load: ' + (verified.stderr or verified.stdout)[-1000:])
            (model_path(root, identifier) / '.ready').write_text('DBS model verified offline\n', encoding='utf-8')
        if identifier == 'bandit-v2':
            job['step'] = 'model'
            directory = model_path(root, identifier)
            directory.mkdir(parents=True, exist_ok=True)
            verified = subprocess.run([sys.executable, '-c',
                'from bandit_infer import BanditSession; import sys; '
                's=BanditSession("v2-multi", device="cpu", weights_dir=__import__("pathlib").Path(sys.argv[1])); '
                's.load(); s.close()', str(directory)], capture_output=True, text=True, timeout=1800)
            if verified.returncode:
                raise RuntimeError('BandIt v2 checkpoint could not load: ' + (verified.stderr or verified.stdout)[-1000:])
            (directory / '.ready').write_text('Official checkpoint verified and loaded\n', encoding='utf-8')
        state = status(root, identifier)['state']
        if state not in ('ready', 'access', 'service'):
            raise RuntimeError(f'Installation finished but {identifier} is still missing required files or packages ({state}).')
        job['step'] = 'complete'
        job['progress'] = 100
        job['state'] = 'done'
    except Exception as exc:
        job['state'] = 'failed'
        job['error'] = str(exc)[-1200:]

def _download_vieneu(job: dict) -> None:
    """Populate the exact HF cache used by VieNeu before generation begins."""
    from huggingface_hub import HfApi, hf_hub_download, try_to_load_from_cache

    api = HfApi()
    sizes = {}
    for repo, files in VIENEU_FILES.items():
        siblings = api.model_info(repo, files_metadata=True).siblings or []
        known = {file.rfilename: file.size or 0 for file in siblings}
        for filename in files:
            if filename not in known:
                raise RuntimeError(f'Missing VieNeu model file: {repo}/{filename}')
            sizes[repo, filename] = known[filename]
    total = sum(sizes.values())
    completed = 0
    job['total_bytes'] = total
    job['progress'] = 0 if total else None
    for repo, files in VIENEU_FILES.items():
        for filename in files:
            job['file'] = filename
            if not isinstance(try_to_load_from_cache(repo, filename), str):
                from huggingface_hub.constants import HF_HUB_CACHE
                blobs = Path(HF_HUB_CACHE) / ('models--' + repo.replace('/', '--')) / 'blobs'
                finished = threading.Event()
                started = time.time()
                size = sizes[repo, filename]

                def watch_download():
                    while not finished.wait(0.4):
                        try:
                            current = max((p.stat().st_size for p in blobs.glob('*.incomplete')
                                           if p.stat().st_mtime >= started - 2), default=0)
                            if total and current:
                                job['completed_bytes'] = min(total, completed + min(size, current))
                                job['progress'] = min(99, round(100 * job['completed_bytes'] / total))
                        except OSError:
                            continue

                watcher = threading.Thread(target=watch_download, daemon=True)
                watcher.start()
                try:
                    hf_hub_download(repo_id=repo, filename=filename)
                finally:
                    finished.set()
                    watcher.join(timeout=1)
            completed += sizes[repo, filename]
            job['completed_bytes'] = completed
            job['progress'] = min(99, round(100 * completed / total)) if total else None

def _download_model(root: Path, identifier: str, job: dict) -> None:
    """Download one file at a time so the UI can report measured bytes."""
    from huggingface_hub import HfApi, hf_hub_download

    spec = SPECS[identifier]
    token = get_token()
    files = HfApi().model_info(spec['repo'], token=token, files_metadata=True).siblings or []
    patterns = spec.get('pattern', '*').split(',')
    selected = [file for file in files if any(fnmatch.fnmatch(file.rfilename, pattern) for pattern in patterns)]
    if not selected:
        raise RuntimeError('No model files matched the provider configuration.')
    total = sum(max(0, file.size or 0) for file in selected)
    completed = 0
    job['total_bytes'] = total
    job['completed_bytes'] = 0
    job['progress'] = 0 if total else None
    directory = model_path(root, identifier)
    for file in selected:
        size = max(0, file.size or 0)
        job['file'] = file.rfilename
        existing = directory / file.rfilename
        if existing.is_file() and size and existing.stat().st_size == size:
            completed += size
            job['completed_bytes'] = completed
            job['progress'] = min(99, round(completed * 100 / total)) if total else None
            continue

        # huggingface_hub 0.36 (pinned by qwen-asr) has no tqdm_class argument
        # on hf_hub_download. Monitor its on-disk .incomplete file instead.
        finished = threading.Event()
        download_dir = directory / '.cache' / 'huggingface' / 'download' / Path(file.rfilename).parent
        started = time.time()

        def watch_download():
            while not finished.wait(0.4):
                try:
                    candidates = (p.stat().st_size for p in download_dir.glob('*.incomplete')
                                  if p.stat().st_mtime >= started - 2)
                    current = min(size, max(candidates, default=0))
                    if total and current:
                        job['completed_bytes'] = min(total, completed + current)
                        job['progress'] = min(99, round(job['completed_bytes'] * 100 / total))
                except OSError:
                    continue

        watcher = threading.Thread(target=watch_download, daemon=True)
        watcher.start()
        try:
            hf_hub_download(repo_id=spec['repo'], filename=file.rfilename,
                            local_dir=str(directory), token=token)
        finally:
            finished.set()
            watcher.join(timeout=1)
        completed += size
        job['completed_bytes'] = completed
        job['progress'] = min(99, round(completed * 100 / total)) if total else None
