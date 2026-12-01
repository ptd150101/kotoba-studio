import os
import subprocess
import sys
import tempfile
import time
import io
import zipfile
from pathlib import Path

os.environ['KOTOBA_DATA'] = tempfile.mkdtemp(prefix='kotoba-test-')
from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)

def test_realign_rejects_edit_during_worker_inference(monkeypatch):
    from app import main
    project=create(); pid=project['id']
    segment=client.post(f'/api/projects/{pid}/segments',json={
        'start':0,'end':1,'japanese':'今日[きょう]。'}).json()
    monkeypatch.setenv('KOTOBA_WORKER','test-worker')
    original_run=subprocess.run
    def run(command,*args,**kwargs):
        if command==['test-worker']:
            with main.database() as db:
                db.execute('UPDATE segments SET japanese=? WHERE id=?',('明日[あした]。',segment['id']))
            return subprocess.CompletedProcess(command,0,stdout='{"timing":[{"text":"今日","start":0,"end":0.4,"char_start":0,"char_end":2,"status":"aligned"}]}')
        return original_run(command,*args,**kwargs)
    monkeypatch.setattr(main.subprocess,'run',run)
    response=client.post(f"/api/projects/{pid}/segments/{segment['id']}/realign")
    assert response.status_code==409,response.text
    updated=client.get(f"/api/projects/{pid}/segments/{segment['id']}").json()
    assert updated['japanese']=='明日[あした]。' and updated['timing']==[]

def test_realign_keeps_canonical_partial_tokens_without_remapping(monkeypatch):
    from app import main
    project=create(); pid=project['id']
    segment=client.post(f'/api/projects/{pid}/segments',json={
        'start':0,'end':1,'japanese':'今日[きょう]は。'}).json()
    monkeypatch.setenv('KOTOBA_WORKER','test-worker')
    original_run=subprocess.run
    def run(command,*args,**kwargs):
        if command==['test-worker']:
            return subprocess.CompletedProcess(command,0,stdout='{"timing":['
                '{"text":"今日","start":0,"end":0.4,"char_start":0,"char_end":2,"status":"aligned"},'
                '{"text":"未知","start":0.5,"end":0.7,"status":"unaligned"}]}')
        return original_run(command,*args,**kwargs)
    monkeypatch.setattr(main.subprocess,'run',run)
    response=client.post(f"/api/projects/{pid}/segments/{segment['id']}/realign")
    assert response.status_code==200,response.text
    assert response.json()['alignment_status']=='partial'
    assert response.json()['timing'][0]['char_start']==0
    assert response.json()['timing'][1]['status']=='unaligned'

def video_bytes():
    output = Path(os.environ['KOTOBA_DATA']) / 'test.mp4'
    subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-y','-f','lavfi','-i','color=c=black:s=320x180:r=25',
       '-f','lavfi','-i','sine=frequency=500:duration=2','-t','2','-c:v','libx264','-c:a','aac',str(output)],check=True)
    return output.read_bytes()

def create():
    result=client.post('/api/projects', data={'name':'Một ngày đẹp trời'},files={'file':('sample.mp4',video_bytes(),'video/mp4')})
    assert result.status_code==201, result.text
    return result.json()

def test_video_upload_audio_segment_and_exports():
    project=create();pid=project['id']
    assert len(project['audio_streams'])==1
    stream=project['audio_streams'][0]['index']
    assert client.patch(f'/api/projects/{pid}/audio',json={'audio_stream':stream,'channel':'left'}).status_code==422
    assert client.patch(f'/api/projects/{pid}/audio',json={'audio_stream':stream,'channel':'mix'}).status_code==200
    assert client.get(f'/api/projects/{pid}/video',headers={'Range':'bytes=0-99'}).status_code in (200,206)
    assert client.get(f'/api/projects/{pid}/preview').status_code == 200
    assert client.get(f'/api/projects/{pid}/preview').content == Path(project['video_path']).read_bytes()
    poster=client.get(f'/api/projects/{pid}/poster')
    assert poster.status_code==200 and poster.content.startswith(b'\xff\xd8')
    assert client.post(f'/api/projects/{pid}/segments',json={'start':2,'end':1,'japanese':'日本語'}).status_code==422
    assert client.post(f'/api/projects/{pid}/segments',json={'start':1,'end':5,'japanese':'日本語'}).status_code==422
    r=client.post(f'/api/projects/{pid}/segments',json={'start':0,'end':1.5,'japanese':'今日[きょう]は晴[は]れ','vietnamese':'Hôm nay trời nắng','flagged':True})
    assert r.status_code==201,r.text
    sid=r.json()['id']
    assert len(client.get(f'/api/projects/{pid}').json()['segments'])==1
    assert '今日' in client.get(f'/api/projects/{pid}/export/ass').text
    assert 'Hôm nay trời nắng' in client.get(f'/api/projects/{pid}/export/csv').text
    rendered=client.get(f'/api/projects/{pid}/render')
    assert rendered.status_code==200, rendered.text[:200] if rendered.status_code!=200 else ''
    assert rendered.content[:4] != b''
    preview=client.get(f'/api/projects/{pid}/render?preview=true')
    assert preview.status_code==200
    assert preview.headers['content-disposition']=='inline'
    assert client.get(f'/api/projects/{pid}/export/json').json()['segments'][0]['flagged']
    body=r.json();body['flagged']=False
    assert client.put(f'/api/projects/{pid}/segments/{sid}',json=body).json()['flagged'] is False
    assert client.delete(f'/api/projects/{pid}/segments/{sid}').status_code==204
    assert client.get(f'/api/projects/{pid}').json()['segments']==[]

def test_invalid_upload_and_worker_unavailable():
    assert client.post('/api/projects',data={'name':'wrong'},files={'file':('x.txt',b'x')}).status_code==415
    assert client.post('/api/projects',data={'name':'broken'},files={'file':('x.mp4',b'invalid')}).status_code==422
    pid=create()['id']
    response=client.post(f'/api/projects/{pid}/process',json={'mode':'subtitle'})
    assert response.status_code==503
    assert 'not configured' in response.json()['detail']
    assert client.get('/api/projects/unknown').status_code==404

def test_worker_contract_and_quality_gate(tmp_path, monkeypatch):
    script=tmp_path/'worker.py'
    script.write_text('''#!/usr/bin/env python3
import json, sys, time
payload=json.load(sys.stdin)
if payload.get('action') == 'align':
    print(json.dumps({'timing':[{'text':'今日','start':0.1,'end':0.4}]}))
    sys.exit(0)
assert payload['audio'].endswith('-audio.wav')
print('KOTOBA_PROGRESS '+json.dumps({'stage':'startup','progress':20,'detail':'torch'}),file=sys.stderr,flush=True)
time.sleep(.2)
print('KOTOBA_PROGRESS '+json.dumps({'stage':'vad','progress':28,'total':2}),file=sys.stderr,flush=True)
print('KOTOBA_PROGRESS '+json.dumps({'stage':'asr','progress':55,'completed':1,'total':2}),file=sys.stderr,flush=True)
time.sleep(.4)
print(json.dumps({'segments':[{'start':0.1,'end':1.2,'japanese':'今日[きょう]はいい天気です。','vietnamese':'','timing':[]}]}))
''',encoding='utf-8')
    if os.name == 'nt':
        worker = tmp_path / 'worker.cmd'
        worker.write_text(f'@echo off\r\n"{sys.executable}" "{script}"\r\n', encoding='utf-8')
    else:
        worker = script
        worker.chmod(0o755)
    monkeypatch.setenv('KOTOBA_WORKER',str(worker))
    pid=create()['id']
    result=client.post(f'/api/projects/{pid}/process',json={'mode':'verbatim','translation':'local'})
    assert result.status_code==202,result.text
    job_id=result.json()['id']
    observed=[]
    for _ in range(100):
        status=client.get(f'/api/projects/{pid}/jobs/{job_id}').json()
        observed.append(status)
        if status['state'] in ('done','failed'):break
        time.sleep(.1)
    assert status['state']=='done',status
    assert any(row['step']=='startup' and row['detail']=='torch' for row in observed),observed
    assert any(row['step']=='asr' and row['completed']==1 and row['total']==2 and row['progress']==55 for row in observed),observed
    project=client.get(f'/api/projects/{pid}').json()
    assert len(project['segments'])==1
    assert project['segments'][0]['flagged'] is True
    sid=project['segments'][0]['id']
    aligned=client.post(f'/api/projects/{pid}/segments/{sid}/realign')
    assert aligned.status_code==200,aligned.text
    assert aligned.json()['timing'][0]['text']=='今日'
    assert project['status']=='complete'
    assert client.get(f'/api/projects/{pid}/jobs').json()[0]['id']==job_id
    assert client.post(f'/api/projects/{pid}/jobs/{job_id}/cancel').status_code==409

def test_pipeline_settings_and_provider_diagnostics():
    diagnostic=client.get('/api/diagnostics')
    assert diagnostic.status_code==200
    assert diagnostic.json()['ffmpeg'] is True
    assert diagnostic.json()['free_gb'] >= 0
    defaults=client.get('/api/settings')
    assert defaults.status_code==200
    assert defaults.json()['vad']=='firered'
    saved=client.put('/api/settings',json={**defaults.json(),'vad':'silero','diarization':'disabled','translation':'none'})
    assert saved.status_code==200
    assert client.get('/api/settings').json()['vad']=='silero'
    assert client.put('/api/settings',json={**defaults.json(),'vad':'unexpected'}).status_code==422
    listed=client.get('/api/providers')
    assert listed.status_code==200
    assert {'firered','silero','webrtc','nemotron','pyannote','ruby','qwen-aligner','hy-mt3'} <= {p['id'] for p in listed.json()['providers']}
    assert client.post('/api/providers/unlisted/install').status_code==404
    assert client.get('/api/installations/unlisted').status_code==404

def test_ass_ruby_placement_and_anki_word_cards():
    pid=create()['id']
    client.post(f'/api/projects/{pid}/segments',json={
        'start':0,'end':1,'japanese':'今日[きょう]の天気[てんき]。','vietnamese':'Thời tiết hôm nay',
        'timing':[{'text':'今日','start':0.1,'end':0.3},{'text':'の','start':0.3,'end':0.4},
                  {'text':'天気','start':0.5,'end':0.8},{'text':'。','start':0.8,'end':.9}]})
    ass=client.get(f'/api/projects/{pid}/export/ass').text
    assert ass.count('\\pos(')==2
    assert 'きょう' in ass and 'てんき' in ass
    csv_text=client.get(f'/api/projects/{pid}/export/csv').text
    assert '今日,きょう' in csv_text and '天気,てんき' in csv_text
    assert '#t=0.1' in csv_text
    bundle=client.get(f'/api/projects/{pid}/export/anki')
    assert bundle.status_code==200,bundle.text[:200] if bundle.status_code!=200 else ''
    with zipfile.ZipFile(io.BytesIO(bundle.content)) as archive:
        assert len([name for name in archive.namelist() if name.endswith('.mp3')])==2
        assert b'[sound:kotoba-' in archive.read('anki.csv')

def test_cancelled_job_preserves_existing_transcript(tmp_path, monkeypatch):
    worker=tmp_path/'slow_worker.py'
    worker.write_text('#!/usr/bin/env python3\nimport time\ntime.sleep(30)\n',encoding='utf-8')
    worker.chmod(0o755)
    monkeypatch.setenv('KOTOBA_WORKER',str(worker))
    pid=create()['id']
    saved=client.post(f'/api/projects/{pid}/segments',json={'start':0,'end':1,'japanese':'元[もと]'}).json()
    started=client.post(f'/api/projects/{pid}/process',json={})
    assert started.status_code==202
    jid=started.json()['id']
    assert client.post(f'/api/projects/{pid}/process',json={}).status_code==409
    cancelled=client.post(f'/api/projects/{pid}/jobs/{jid}/cancel')
    assert cancelled.status_code==200
    for _ in range(100):
        status=client.get(f'/api/projects/{pid}/jobs/{jid}').json()
        if status['state']=='cancelled':break
        time.sleep(.1)
    assert status['state']=='cancelled',status
    assert client.get(f'/api/projects/{pid}').json()['segments'][0]['id']==saved['id']

def test_delete_lesson_removes_project_files_and_related_records():
    import sqlite3
    project=create(); pid=project['id']
    root=Path(os.environ['KOTOBA_DATA'])
    video=next(root.glob(pid+'.*'))
    preview=root / f'{pid}-0-mix-preview.mp4'
    preview.write_bytes(b'cached')
    extra=root / f'{pid}-subtitles.ass'
    extra.write_text('subtitle')
    client.post(f'/api/projects/{pid}/segments',json={'start':0,'end':1,'japanese':'日本語'})
    with sqlite3.connect(root/'studio.db') as db:
        db.execute("INSERT INTO processing_jobs(id,project_id,state,step,settings) VALUES(?,?,?,?,?)",
                   ('old-job',pid,'done','complete','{}'))
        db.execute("CREATE TABLE IF NOT EXISTS subtitle_backups(project_id TEXT PRIMARY KEY,segments TEXT)")
        db.execute("INSERT INTO subtitle_backups(project_id,segments) VALUES(?,?)",(pid,'[]'))
        db.execute("INSERT INTO processing_jobs(id,project_id,state,step,settings) VALUES(?,?,?,?,?)",
                   ('active-job',pid,'running','asr','{}'))
    assert client.delete(f'/api/projects/{pid}').status_code==409
    assert video.exists() and extra.exists()
    with sqlite3.connect(root/'studio.db') as db:
        db.execute("UPDATE processing_jobs SET state='done' WHERE id='active-job'")
    deletion=client.delete(f'/api/projects/{pid}')
    assert deletion.status_code==202 and deletion.json()['state']=='pending'
    assert client.get(f'/api/projects/{pid}').status_code==404
    for _ in range(100):
        if client.get(f'/api/deletions/{pid}').json()['state']=='done':break
        time.sleep(.05)
    assert client.get(f'/api/deletions/{pid}').json()['state']=='done'
    assert all(p['id']!=pid for p in client.get('/api/projects').json())
    assert not video.exists() and not preview.exists() and not extra.exists()
    with sqlite3.connect(root/'studio.db') as db:
        assert db.execute('SELECT count(*) FROM segments WHERE project_id=?',(pid,)).fetchone()[0]==0
        assert db.execute('SELECT count(*) FROM processing_jobs WHERE project_id=?',(pid,)).fetchone()[0]==0
        assert db.execute('SELECT count(*) FROM subtitle_backups WHERE project_id=?',(pid,)).fetchone()[0]==0
    assert client.delete(f'/api/projects/{pid}').status_code==404

def test_delete_returns_before_slow_file_cleanup(monkeypatch):
    from app import main
    original=main._cleanup_project_files
    def slow_cleanup(pid):
        time.sleep(.7)
        original(pid)
    monkeypatch.setattr(main,'_cleanup_project_files',slow_cleanup)
    pid=create()['id']
    started=time.monotonic()
    response=client.delete(f'/api/projects/{pid}')
    assert response.status_code==202
    assert time.monotonic()-started<.5
    assert client.get(f'/api/projects/{pid}').status_code==404
    for _ in range(60):
        if client.get(f'/api/deletions/{pid}').json()['state']=='done':break
        time.sleep(.05)
    assert client.get(f'/api/deletions/{pid}').json()['state']=='done'

def test_non_browser_video_generates_poster_and_atomic_preview(tmp_path):
    source=tmp_path/'legacy.mkv'
    subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-y',
       '-f','lavfi','-i','color=c=blue:s=320x180:r=25',
       '-f','lavfi','-i','sine=frequency=700:duration=2',
       '-t','2','-c:v','mpeg4','-c:a','aac',str(source)],check=True)
    created=client.post('/api/projects',data={'name':'Legacy'},
       files={'file':('legacy.mkv',source.read_bytes(),'video/x-matroska')})
    assert created.status_code==201,created.text
    pid=created.json()['id']
    poster=client.get(f'/api/projects/{pid}/poster')
    assert poster.status_code==200 and poster.content.startswith(b'\xff\xd8')
    preview=client.get(f'/api/projects/{pid}/preview')
    assert preview.status_code==200 and preview.content[:4]!=b''
    assert not list(Path(os.environ['KOTOBA_DATA']).glob(f'{pid}*partial*'))

def test_japanese_edit_invalidates_timing_without_changing_translation():
    project=create();pid=project['id']
    added=client.post(f'/api/projects/{pid}/segments',json={
        'start':0,'end':1,'japanese':'今日[きょう]です。','vietnamese':'Hôm nay.',
        'timing':[{'text':'今日','start':0,'end':.4}]}).json()
    sid=added['id']
    unchanged=client.put(f'/api/projects/{pid}/segments/{sid}',json={**added,'vietnamese':'Hôm nay nhé.'})
    assert unchanged.status_code==200 and unchanged.json()['timing']==added['timing']
    edited=client.put(f'/api/projects/{pid}/segments/{sid}',json={**added,'japanese':'明日[あした]です。'})
    assert edited.status_code==200
    assert edited.json()['alignment_status']=='stale' and edited.json()['timing']==[]
    assert edited.json()['flagged'] is True

def test_legacy_timing_and_metrics_endpoint():
    project=create();pid=project['id']
    segment=client.post(f'/api/projects/{pid}/segments',json={
        'start':0,'end':1,'japanese':'日本語','timing':[{'text':'日本語','start':0,'end':.8}]}).json()
    assert segment['alignment_status']=='legacy'
    assert segment['timing'][0]['text']=='日本語'
    assert client.get(f'/api/projects/{pid}/jobs/missing/metrics').status_code==404
