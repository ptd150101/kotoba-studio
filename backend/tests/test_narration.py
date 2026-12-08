import shutil
import time
import threading
import uuid
import wave

import pytest

from app.narration import RATE, build_track, fingerprint


@pytest.mark.skipif(not shutil.which('ffmpeg'), reason='FFmpeg required')
def test_track_uses_cue_times_and_skips_overflow_without_cutting_speech(tmp_path):
    project = {'duration':4.0,'audio_stream':1,'channel':'left'}
    rows = [
        {'id':'a','start':0.5,'end':1.5,'vietnamese':'Xin chào'},
        {'id':'b','start':1.5,'end':2.0,'vietnamese':'Một câu quá dài'},
        {'id':'c','start':2.5,'end':3.5,'vietnamese':'Tạm biệt'},
    ]
    calls = []
    def fake_tts(text,path):
        calls.append(text)
        seconds = 1.0 if text != 'Một câu quá dài' else 2.0
        with wave.open(str(path),'wb') as file:
            file.setnchannels(1);file.setsampwidth(2);file.setframerate(RATE)
            file.writeframes(b'\x00\x20' * round(RATE * seconds))
    first,report = build_track(project,rows,tmp_path,'3.8.5',lambda *_:None,lambda:False,fake_tts,lambda *_:'')
    assert report['intervals'] == [[.5,1.5],[2.5,3.5]]
    assert report['warnings'] == ['b'] and report['completed'] == 2
    assert first.is_file()
    build_track(project,rows,tmp_path,'3.8.5',lambda *_:None,lambda:False,fake_tts,lambda *_:'')
    assert calls == ['Xin chào','Một câu quá dài','Tạm biệt']
    assert fingerprint(project,rows,'3.8.5') != fingerprint(project,[{**rows[0],'vietnamese':'Đổi bản dịch'},*rows[1:]],'3.8.5')


def test_cancellation_before_synthesis(tmp_path):
    with pytest.raises(InterruptedError):
        build_track({'duration':3,'audio_stream':0,'channel':'mix'},
                    [{'id':'a','start':0,'end':2,'vietnamese':'Xin chào'}],tmp_path,'3.8.5',
                    lambda *_:None,lambda:True,lambda *_:pytest.fail('synthesis should not run'))


@pytest.mark.skipif(not shutil.which('ffmpeg'), reason='FFmpeg required')
def test_long_narration_is_rewritten_without_changing_lesson_translation(tmp_path):
    row={'id':'a','japanese':'今日は寿司を食べます。','start':0,'end':2,
         'vietnamese':'Hôm nay tôi sẽ đi ăn một bữa sushi rất ngon cùng với mọi người.'}
    project={'duration':2,'audio_stream':0,'channel':'mix'}
    rewrites=[]
    def fake_tts(text,path):
        seconds=3 if text==row['vietnamese'] else 1
        with wave.open(str(path),'wb') as file:
            file.setnchannels(1);file.setsampwidth(2);file.setframerate(RATE)
            file.writeframes(b'\0\0'*round(RATE*seconds))
    def rewrite(japanese,text,available):
        rewrites.append((japanese,available))
        return 'Hôm nay tôi ăn sushi.'
    _,report=build_track(project,[row],tmp_path,'3.8.5',lambda *_:None,lambda:False,fake_tts,rewrite)
    assert report['warnings']==[] and report['spoken_lines']=={'a':'Hôm nay tôi ăn sushi.'}
    assert row['vietnamese'].startswith('Hôm nay tôi sẽ')
    assert rewrites==[(row['japanese'],2)]
    build_track(project,[row],tmp_path,'3.8.5',lambda *_:None,lambda:False,fake_tts,rewrite)
    assert len(rewrites)==1


@pytest.mark.skipif(not shutil.which('ffmpeg'), reason='FFmpeg required')
def test_mild_overflow_is_fitted_without_running_into_next_line(tmp_path):
    def fake_tts(_text,path):
        with wave.open(str(path),'wb') as file:
            file.setnchannels(1);file.setsampwidth(2);file.setframerate(RATE)
            file.writeframes(b'\x00\x20'*round(RATE*1.1))
    _,report=build_track({'duration':2,'audio_stream':0,'channel':'mix'},[
        {'id':'a','start':0,'end':1,'vietnamese':'Xin chào'},
        {'id':'b','start':1,'end':2,'vietnamese':'Tạm biệt'},
    ],tmp_path,'3.8.5',lambda *_:None,lambda:False,fake_tts)
    assert report['warnings']==[]
    assert report['intervals'][0][1]<=1
    assert report['intervals'][1][0]==1


@pytest.mark.skipif(not shutil.which('ffmpeg'), reason='FFmpeg required')
def test_voice_can_finish_in_pause_after_original_cue(tmp_path):
    def fake_tts(_text,path):
        with wave.open(str(path),'wb') as file:
            file.setnchannels(1);file.setsampwidth(2);file.setframerate(RATE)
            file.writeframes(b'\x00\x20'*round(RATE*1.5))
    _,report=build_track({'duration':4,'audio_stream':0,'channel':'mix'},[
        {'id':'a','start':0,'end':1,'vietnamese':'Một câu nói'},
        {'id':'b','start':2,'end':4,'vietnamese':'Câu tiếp'},
    ],tmp_path,'3.8.5',lambda *_:None,lambda:False,fake_tts)
    assert report['warnings']==[]
    assert report['intervals'][0]==[0,1.5]
    assert report['intervals'][1][0]==2


@pytest.mark.skipif(not shutil.which('ffmpeg'), reason='FFmpeg required')
def test_api_invalidates_audio_when_translation_changes(tmp_path,monkeypatch):
    from fastapi.testclient import TestClient
    from app import main, narration
    pid,sid=str(uuid.uuid4()),str(uuid.uuid4())
    monkeypatch.setattr(main,'ROOT',tmp_path)
    monkeypatch.setattr(main,'narration_version',lambda:'3.8.5')
    monkeypatch.setattr(main.providers,'status',lambda root,identifier:{'installed':True})
    monkeypatch.setattr(main.dialogue,'stem_key',lambda project,provider='dialogue-separator':'test-stems')
    def fake_separate(project,folder,model_dir,progress,cancelled,provider='dialogue-separator'):
        for name in ('background','dialogue'):
            (folder/f'test-stems.{name}.m4a').write_bytes(b'fake audio')
        progress(1,1)
    monkeypatch.setattr(main.dialogue,'separate',fake_separate)
    def fake_tts(text,path):
        with wave.open(str(path),'wb') as file:
            file.setnchannels(1);file.setsampwidth(2);file.setframerate(RATE)
            file.writeframes(b'\x00\x20'*RATE)
    actual=narration.build_track
    monkeypatch.setattr(narration,'build_track',lambda *args:actual(*args,synthesize_clip=fake_tts))
    with main.database() as db:
        db.execute("INSERT INTO projects(id,name,duration,audio_streams) VALUES(?,?,?,?)",(pid,'Narration test',3,'[]'))
        db.execute("INSERT INTO segments(id,project_id,start,end,japanese,vietnamese) VALUES(?,?,?,?,?,?)",(sid,pid,0,2,'こんにちは','Xin chào'))
    client=TestClient(main.app)
    try:
        assert client.get(f'/api/projects/{pid}/narration').json()['state']=='missing'
        assert client.post(f'/api/projects/{pid}/narration').status_code==202
        for _ in range(100):
            status=client.get(f'/api/projects/{pid}/narration').json()
            if status['state'] in ('ready','failed'):break
            time.sleep(.05)
        assert status['state']=='ready',status
        assert client.get(f'/api/projects/{pid}/narration/audio').status_code==200
        assert client.get(f'/api/projects/{pid}/narration/stems/background').status_code==200
        assert client.get(f'/api/projects/{pid}/narration/stems/dialogue').status_code==200
        updated=client.get(f'/api/projects/{pid}/segments/{sid}').json()
        updated['vietnamese']='Câu khác'
        assert client.put(f'/api/projects/{pid}/segments/{sid}',json=updated).status_code==200
        assert client.get(f'/api/projects/{pid}/narration').json()['state']=='stale'
        assert client.get(f'/api/projects/{pid}/narration/audio').status_code==404
    finally:
        with main.database() as db:
            db.execute('DELETE FROM narration_jobs WHERE project_id=?',(pid,))
            db.execute('DELETE FROM segments WHERE project_id=?',(pid,))
            db.execute('DELETE FROM projects WHERE id=?',(pid,))


@pytest.mark.skipif(not shutil.which('ffmpeg'), reason='FFmpeg required')
def test_cancel_generation_stops_before_next_line(tmp_path,monkeypatch):
    from fastapi.testclient import TestClient
    from app import main,narration
    pid=str(uuid.uuid4()); started=threading.Event(); resume=threading.Event(); calls=[]
    monkeypatch.setattr(main,'ROOT',tmp_path)
    monkeypatch.setattr(main,'narration_version',lambda:'3.8.5')
    monkeypatch.setattr(main.providers,'status',lambda root,identifier:{'installed':True})
    monkeypatch.setattr(main.dialogue,'stem_key',lambda project,provider='dialogue-separator':'test-stems')
    def fake_separate(project,folder,model_dir,progress,cancelled,provider='dialogue-separator'):
        for name in ('background','dialogue'):
            (folder/f'test-stems.{name}.m4a').write_bytes(b'fake audio')
        progress(1,1)
    monkeypatch.setattr(main.dialogue,'separate',fake_separate)
    def fake_tts(text,path):
        calls.append(text);started.set();assert resume.wait(5)
        with wave.open(str(path),'wb') as file:
            file.setnchannels(1);file.setsampwidth(2);file.setframerate(RATE);file.writeframes(b'\0\0'*RATE)
    actual=narration.build_track
    monkeypatch.setattr(narration,'build_track',lambda *args:actual(*args,synthesize_clip=fake_tts))
    with main.database() as db:
        db.execute("INSERT INTO projects(id,name,duration,audio_streams) VALUES(?,?,?,?)",(pid,'Cancel test',4,'[]'))
        for i in range(2):
            db.execute('INSERT INTO segments(id,project_id,start,end,japanese,vietnamese) VALUES(?,?,?,?,?,?)',
                       (str(uuid.uuid4()),pid,i*2,i*2+1.5,'はい',f'Line {i}'))
    client=TestClient(main.app)
    try:
        assert client.post(f'/api/projects/{pid}/narration').status_code==202
        assert started.wait(5)
        assert client.post(f'/api/projects/{pid}/narration/cancel').json()['state']=='cancelling'
        resume.set()
        for _ in range(100):
            state=client.get(f'/api/projects/{pid}/narration').json()['state']
            if state=='cancelled':break
            time.sleep(.05)
        assert state=='cancelled' and calls==['Line 0']
        assert client.get(f'/api/projects/{pid}/narration/audio').status_code==404
    finally:
        resume.set()
        with main.database() as db:
            db.execute('DELETE FROM narration_jobs WHERE project_id=?',(pid,))
            db.execute('DELETE FROM segments WHERE project_id=?',(pid,))
            db.execute('DELETE FROM projects WHERE id=?',(pid,))


def test_separator_selection_preserves_legacy_settings_and_changes_fingerprint(monkeypatch):
    from app import main
    from fastapi.testclient import TestClient
    with main.database() as db:
        previous=db.execute("SELECT value FROM settings WHERE key='pipeline'").fetchone()
        db.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('pipeline',?)",
                   ('{"vad":"silero"}',))
    try:
        client=TestClient(main.app)
        old=client.get('/api/settings').json()
        assert old['vad']=='silero' and old['dialogue_separator']=='dialogue-separator'
        assert client.put('/api/settings',json={**old,'dialogue_separator':'bandit-v2'}).status_code==200
        assert main.narration_separator()=='bandit-v2'
        assert main.narration_model_version('3.8.5','dialogue-separator')=='3.8.5'
        assert main.narration_model_version('3.8.5','bandit-v2')!='3.8.5'
        assert client.put('/api/settings',json={**old,'dialogue_separator':'unlisted'}).status_code==422
    finally:
        with main.database() as db:
            if previous:
                db.execute("UPDATE settings SET value=? WHERE key='pipeline'",(previous['value'],))
            else:
                db.execute("DELETE FROM settings WHERE key='pipeline'")
