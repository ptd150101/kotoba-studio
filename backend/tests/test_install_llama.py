import hashlib
import io
import json
import zipfile

import pytest
from app import install_llama


def archive(name, payload=b'ok'):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as output:
        output.writestr(name, payload)
    return buffer.getvalue()


def test_official_binary_install_and_reuse(tmp_path, monkeypatch):
    binary = archive('bin/llama-server.exe')
    runtime = archive('bin/cudart64_12.dll')
    assets = [
        {'name': 'llama-b100-bin-win-cuda-12.4-x64.zip', 'browser_download_url': 'https://github.com/a', 'digest': 'sha256:' + hashlib.sha256(binary).hexdigest()},
        {'name': 'cudart-llama-bin-win-cuda-12.4-x64.zip', 'browser_download_url': 'https://github.com/b', 'digest': 'sha256:' + hashlib.sha256(runtime).hexdigest()},
    ]
    urls = {install_llama.RELEASE: json.dumps({'assets': assets}).encode(), 'https://github.com/a': binary, 'https://github.com/b': runtime}
    monkeypatch.setattr(install_llama, 'DEST', tmp_path/'llama.cpp')
    monkeypatch.setattr(install_llama, 'fetch', lambda url: urls[url])
    assert install_llama.install().exists()
    assert install_llama.install().read_bytes() == b'ok'
    assert (tmp_path/'llama.cpp'/'cudart64_12.dll').exists()


def test_rejects_missing_or_mismatched_release(tmp_path, monkeypatch):
    monkeypatch.setattr(install_llama, 'DEST', tmp_path/'llama.cpp')
    monkeypatch.setattr(install_llama, 'fetch', lambda url: json.dumps({'assets': []}).encode())
    with pytest.raises(RuntimeError, match='both Windows CUDA'):
        install_llama.install()
    assert not (tmp_path/'llama.cpp').exists()
