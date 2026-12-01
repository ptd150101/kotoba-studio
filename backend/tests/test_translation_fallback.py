from app.worker_local import translate_segments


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
