import sys
from types import SimpleNamespace

import pytest

from app import worker_local


def test_auto_diarization_marks_review_when_nemotron_is_incompatible(monkeypatch):
    class MissingProcessor:
        @staticmethod
        def from_pretrained(_model):
            raise OSError('model architecture is not supported')

    monkeypatch.setitem(sys.modules, 'torch', SimpleNamespace())
    monkeypatch.setitem(sys.modules, 'transformers', SimpleNamespace(
        AutoProcessor=MissingProcessor,
        AutoModelForAudioFrameClassification=object,
    ))
    monkeypatch.delenv('HF_TOKEN', raising=False)

    assert worker_local.diarize('unused.wav', 'auto', []) == ([], True)
    with pytest.raises(RuntimeError, match='newer Transformers'):
        worker_local.diarize('unused.wav', 'nemotron', [])
