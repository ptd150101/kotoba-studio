from app.worker_local import translate_segments
import pytest


def test_local_translator_omits_unused_token_type_ids(monkeypatch, tmp_path):
    import contextlib
    import sys
    from types import SimpleNamespace
    from app import worker_local

    (tmp_path / 'hy-transformers').mkdir()
    monkeypatch.setattr(worker_local, 'MODEL_ROOT', tmp_path)

    class Inputs(dict):
        def to(self, device):
            return self

    class Tokenizer:
        def apply_chat_template(self, *args, **kwargs):
            return Inputs(input_ids=SimpleNamespace(shape=(1, 2)), token_type_ids='unsupported')

        def decode(self, tokens, **kwargs):
            return 'Bản dịch'

    class Model:
        device = 'cpu'

        def eval(self):
            pass

        def generate(self, **kwargs):
            assert 'token_type_ids' not in kwargs
            assert 'input_ids' in kwargs
            return [[0, 1, 2]]

    monkeypatch.setitem(sys.modules, 'torch', SimpleNamespace(float16='fp16', inference_mode=contextlib.nullcontext))
    monkeypatch.setitem(sys.modules, 'transformers', SimpleNamespace(
        AutoTokenizer=SimpleNamespace(from_pretrained=lambda *a, **kw: Tokenizer()),
        AutoModelForCausalLM=SimpleNamespace(from_pretrained=lambda *a, **kw: Model()),
    ))
    assert worker_local.local_translator()('こんにちは', '') == 'Bản dịch'


def test_server_failure_switches_once_and_reuses_local_translator():
    calls={'server':0,'load':0}
    def server(*_):
        calls['server']+=1
        raise TimeoutError('offline')
    def local():
        calls['load']+=1
        return lambda text, context: text+' translated'
    segments=[{'japanese':'今日[きょう]','flagged':False,'vietnamese':''} for _ in range(3)]
    translate_segments(segments,server,local)
    assert calls=={'server':1,'load':1}
    assert all(s['vietnamese']=='今日 translated' for s in segments)


def test_fallback_load_failure_stops_once_and_keeps_completed_translation():
    calls={'server':0,'load':0}
    def server(text, _):
        calls['server']+=1
        if calls['server']==1:return 'translated'
        raise TimeoutError('offline')
    def local():
        calls['load']+=1
        raise RuntimeError('CUDA OOM')
    segments=[{'japanese':'今日','flagged':False,'vietnamese':''} for _ in range(3)]
    with pytest.raises(RuntimeError,match='neither provider'):
        translate_segments(segments,server,local)
    assert calls=={'server':2,'load':1}
    assert segments[0]['vietnamese']=='translated'


def test_concurrent_translation_keeps_order_and_previous_context():
    calls=[]
    def server(text,previous):
        calls.append((text,previous))
        return text+' translated'
    segments=[{'japanese':text,'flagged':False,'vietnamese':''} for text in ('今日','明日','学校')]
    translate_segments(segments,server=server,concurrency=2)
    assert set(calls)=={('今日',''),('明日','今日'),('学校','明日')}
    assert [s['vietnamese'] for s in segments]==['今日 translated','明日 translated','学校 translated']


def test_batch_order_and_oom_recovery(monkeypatch):
    import sys
    from types import SimpleNamespace
    from app.worker_local import inference_batches
    class OOM(Exception): pass
    monkeypatch.setitem(sys.modules,'torch',SimpleNamespace(cuda=SimpleNamespace(OutOfMemoryError=OOM,empty_cache=lambda:None)))
    calls=[]
    def infer(batch):
        calls.append(len(batch))
        if len(batch)>2:raise OOM()
        return [i*2 for i in batch]
    assert list(inference_batches(list(range(5)),infer,4))==[(i,i*2) for i in range(5)]
    assert calls==[4,2,2,1]


def test_checkpoint_keeps_successful_translation_and_resume_skips_it(tmp_path):
    from app.worker_local import write_checkpoint
    import json
    path=tmp_path/'saved.json'
    segments=[{'japanese':'今日','vietnamese':'already translated','flagged':False},{'japanese':'明日','vietnamese':'','flagged':False}]
    calls=[]
    def server(text,previous):
        calls.append((text,previous))
        return 'translated'
    translate_segments(segments,server,concurrency=2,checkpoint=lambda rows:write_checkpoint(path,'key',rows))
    assert calls==[('明日','今日')]
    assert json.loads(path.read_text(encoding='utf-8'))['segments']==segments
