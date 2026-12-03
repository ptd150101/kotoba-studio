import pytest
import sys
from types import SimpleNamespace

from app import worker_local, providers


def test_auto_diarization_reports_fallback_when_nemotron_is_not_installed(monkeypatch):
    monkeypatch.setitem(sys.modules, 'torch', SimpleNamespace())
    monkeypatch.setattr(providers, 'nemotron_runtime_ready', lambda _root: False)
    monkeypatch.setattr(worker_local, 'get_token', lambda: None)

    assert worker_local.diarize('unused.wav', 'auto', []) == ([], True)
    with pytest.raises(RuntimeError, match='not installed'):
        worker_local.diarize('unused.wav', 'nemotron', [])


def test_auto_continues_if_pyannote_crashes_but_explicit_provider_fails(monkeypatch):
    monkeypatch.setitem(sys.modules, 'torch', SimpleNamespace(cuda=SimpleNamespace(is_available=lambda:False)))
    monkeypatch.setitem(sys.modules, 'pyannote', SimpleNamespace(audio=SimpleNamespace()))
    class BrokenPipeline:
        @staticmethod
        def from_pretrained(*_args, **_kwargs):
            raise RuntimeError('model incompatible')
    monkeypatch.setitem(sys.modules, 'pyannote.audio', SimpleNamespace(Pipeline=BrokenPipeline))
    monkeypatch.setattr(worker_local, 'get_token', lambda:'test-token')
    monkeypatch.setattr(providers, 'nemotron_runtime_ready', lambda _root:False)
    assert worker_local.diarize('unused.wav','auto',[]) == ([],True)
    with pytest.raises(RuntimeError,match='model incompatible'):
        worker_local.diarize('unused.wav','pyannote',[])
