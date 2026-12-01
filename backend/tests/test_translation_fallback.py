from app.worker_local import translate_segments
import pytest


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
