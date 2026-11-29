"""Download the default model weights after uv sync. Safe to rerun."""
from __future__ import annotations
import os
from pathlib import Path
from huggingface_hub import snapshot_download
from .providers import SPECS, model_path

ROOT = Path(os.environ.get('KOTOBA_DATA', Path(__file__).resolve().parents[1] / 'data'))
DEFAULTS = ('firered', 'ruby', 'qwen-aligner', 'hy-mt3')

def main():
    import torch
    if not torch.cuda.is_available():
        raise SystemExit('PyTorch CUDA unavailable. Update your NVIDIA driver and check the CUDA build before continuing.')
    for identifier in DEFAULTS:
        spec = SPECS[identifier]
        print(f'Downloading {spec["name"]}...', flush=True)
        options = {'repo_id': spec['repo'], 'local_dir': str(model_path(ROOT, identifier))}
        if spec.get('pattern'):
            options['allow_patterns'] = spec['pattern'].split(',')
        snapshot_download(**options)
    print('Downloading Hy-MT3 Transformers fallback...', flush=True)
    snapshot_download(repo_id='tencent/Hy-MT3-1.8B', local_dir=str(model_path(ROOT, 'hy-transformers')))
    if os.environ.get('HF_TOKEN'):
        print('Downloading pyannote fallback...', flush=True)
        snapshot_download(repo_id=SPECS['pyannote']['repo'], local_dir=str(model_path(ROOT, 'pyannote')), token=os.environ['HF_TOKEN'])
    else:
        print('pyannote fallback needs HF_TOKEN and accepted model terms; configure it later in Settings.', flush=True)
    print('Default model weights ready. Translation uses Transformers until an optional GGUF server is running.', flush=True)

if __name__ == '__main__': main()
