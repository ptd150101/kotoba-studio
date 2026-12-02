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
