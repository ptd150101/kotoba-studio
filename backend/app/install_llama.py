"""Install the official Windows CUDA llama.cpp binary for the local translation server."""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import tempfile
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(os.environ.get('KOTOBA_DATA', Path(__file__).resolve().parents[1] / 'data'))
DEST = ROOT / 'tools' / 'llama.cpp'
RELEASE = 'https://api.github.com/repos/ggml-org/llama.cpp/releases/latest'


def fetch(url: str) -> bytes:
    request = urllib.request.Request(url, headers={'User-Agent': 'kotoba-studio-setup', 'Accept': 'application/vnd.github+json'})
    with urllib.request.urlopen(request, timeout=1800) as response:
        return response.read()


def pick_assets(release: dict) -> list[dict]:
    assets = release.get('assets', [])
    binary = next((a for a in assets if re.fullmatch(r'llama-b\d+-bin-win-cuda-12\.4-x64\.zip', a['name'])), None)
    runtime = next((a for a in assets if a['name'] == 'cudart-llama-bin-win-cuda-12.4-x64.zip'), None)
    if not binary or not runtime:
        raise RuntimeError('Official release does not include both Windows CUDA 12.4 archives')
    return [binary, runtime]


def install():
    existing = DEST / 'llama-server.exe'
    if existing.exists():
        print(f'llama.cpp already installed: {existing}', flush=True)
        return existing
    release = json.loads(fetch(RELEASE))
    assets = pick_assets(release)
    DEST.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=DEST.parent, prefix='llama-install-') as temp:
        staging = Path(temp)
        for asset in assets:
            print(f'Downloading {asset["name"]}...', flush=True)
            data = fetch(asset['browser_download_url'])
            digest = asset.get('digest', '')
            if digest.startswith('sha256:') and hashlib.sha256(data).hexdigest() != digest[7:]:
                raise RuntimeError('llama.cpp archive checksum mismatch')
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                for member in archive.infolist():
                    path = Path(member.filename)
                    if member.is_dir():
                        continue
                    if path.is_absolute() or '..' in path.parts:
                        raise RuntimeError('Unsafe path in llama.cpp archive')
                    target = staging / path.name
                    if target.exists() and target.read_bytes() != archive.read(member):
                        raise RuntimeError('Conflicting file in llama.cpp archives')
                    target.write_bytes(archive.read(member))
        if not (staging / 'llama-server.exe').exists():
            raise RuntimeError('llama-server.exe missing from official archive')
        staging.rename(DEST)
    print(f'llama.cpp ready: {existing}', flush=True)
    return existing


if __name__ == '__main__':
    install()
