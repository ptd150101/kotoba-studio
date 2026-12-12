"""The optional native module must not change existing subtitle behavior."""
import importlib
import pytest
from app import timing


@pytest.mark.parametrize("source,limit", [
    ("今日[きょう]です。明日[あした]も行[い]きます。", 21),
    ("😀𠮷 e\u0301 日本[にほん]語", 5),
    ("日本[に\nほん]語[ご]", 1),
    ("あいうえおかき、さしすせそ", 21),
    ("複雑[ふくざつ[注]]", -1),
    ("日本語", 2**80),
    ("日本語", 2.5),
    ("\ud800日本語", 2),
])
def test_native_and_original_match(monkeypatch, source, limit):
    monkeypatch.setenv("RUST_ANYTHING_MODE", "old")
    original = importlib.reload(timing).subtitle_pages(source, limit)
    monkeypatch.setenv("RUST_ANYTHING_MODE", "new")
    try:
        module = importlib.reload(timing)
    except ImportError:
        pytest.skip("optional Rust extension not built")
    try:
        assert module.subtitle_pages(source, limit) == original
    finally:
        monkeypatch.setenv("RUST_ANYTHING_MODE", "old")
        importlib.reload(timing)
