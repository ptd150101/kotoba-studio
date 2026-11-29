from __future__ import annotations

import csv
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import uuid
import zipfile
from pathlib import Path
from contextlib import contextmanager

from fastapi import FastAPI, File, Form, HTTPException, UploadFile, Request
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field
from . import providers
from .hf_credentials import get_token, save_token

ROOT = Path(os.environ.get("KOTOBA_DATA", Path(__file__).resolve().parents[1] / "data")).resolve()
ROOT.mkdir(parents=True, exist_ok=True)
DB = ROOT / "studio.db"
MAX_UPLOAD = 2 * 1024 * 1024 * 1024
SUPPORTED = {".mp4", ".mkv", ".mov", ".webm", ".m4v"}
app = FastAPI(title="Kotoba Studio API")

@contextmanager
def database():
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()

with database() as db:
    db.execute("""CREATE TABLE IF NOT EXISTS projects (
      id TEXT PRIMARY KEY, name TEXT NOT NULL, video_path TEXT, duration REAL DEFAULT 0,
      audio_streams TEXT DEFAULT '[]', audio_stream INTEGER DEFAULT 0, channel TEXT DEFAULT 'mix',
      status TEXT DEFAULT 'ready', created_at TEXT DEFAULT CURRENT_TIMESTAMP)""")
    db.execute("""CREATE TABLE IF NOT EXISTS segments (
      id TEXT PRIMARY KEY, project_id TEXT NOT NULL, start REAL NOT NULL, end REAL NOT NULL,
      japanese TEXT NOT NULL, vietnamese TEXT DEFAULT '', speaker TEXT DEFAULT '',
      timing TEXT DEFAULT '[]', flagged INTEGER DEFAULT 0,
      FOREIGN KEY(project_id) REFERENCES projects(id))""")
    db.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")

def project_or_404(pid: str):
    with database() as db:
        row = db.execute("SELECT * FROM projects WHERE id=?", (pid,)).fetchone()
    if not row:
        raise HTTPException(404, "Project not found")
    return row

def serialize_project(row):
    result = dict(row)
    result['audio_streams'] = json.loads(result['audio_streams'])
    return result

def serialize_segment(row):
    result = dict(row)
    result['timing'] = json.loads(result['timing'])
    result['flagged'] = bool(result['flagged'])
    return result

class SegmentInput(BaseModel):
    start: float = Field(ge=0)
    end: float = Field(gt=0)
    japanese: str = Field(min_length=1, max_length=2000)
    vietnamese: str = Field(default='', max_length=2000)
    speaker: str = Field(default='', max_length=80)
    timing: list[dict] = Field(default_factory=list)
    flagged: bool = False

class Selection(BaseModel):
    audio_stream: int = Field(ge=0)
    channel: str

class PipelineRequest(BaseModel):
    mode: str = 'subtitle'
    vad: str = 'firered'
    diarization: str = 'auto'
    translation: str = 'local'

class StudioSettings(BaseModel):
    vad: str = 'firered'
    diarization: str = 'auto'
    asr: str = 'ruby'
    alignment: str = 'qwen-aligner'
    translation: str = 'local'

DEFAULT_SETTINGS = StudioSettings()
OPTIONS = {'vad': {'firered', 'silero', 'webrtc'}, 'diarization': {'auto', 'nemotron', 'pyannote', 'disabled'},
           'asr': {'ruby'}, 'alignment': {'qwen-aligner'}, 'translation': {'local', 'none'}}

@app.get('/api/settings')
def get_settings():
    with database() as db:
        row = db.execute("SELECT value FROM settings WHERE key='pipeline'").fetchone()
    return json.loads(row['value']) if row else DEFAULT_SETTINGS.model_dump()

@app.put('/api/settings')
def update_settings(settings: StudioSettings):
    value = settings.model_dump()
    if any(v not in OPTIONS[k] for k, v in value.items()):
        raise HTTPException(422, 'Unknown provider')
    with database() as db:
        db.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('pipeline',?)", (json.dumps(value),))
    return value

@app.get('/api/providers')
def list_providers():
    return {'worker': bool(os.environ.get('KOTOBA_WORKER')), 'providers': [providers.status(ROOT, key) for key in providers.SPECS]}

@app.post('/api/providers/{identifier}/install', status_code=202)
def install_provider(identifier: str, request: Request):
    if request.client and request.client.host not in ('127.0.0.1', '::1', 'localhost', 'testclient'):
        raise HTTPException(403, 'Local installation only')
    if identifier not in providers.SPECS:
        raise HTTPException(404, 'Unknown provider')
    if not providers.status(ROOT, identifier)['can_install']:
        raise HTTPException(409, 'No installation needed; check access or service configuration')
    try:
        return providers.start_install(ROOT, identifier)
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from exc

@app.get('/api/installations')
def installation_jobs():
    return {'jobs': [job.copy() for job in providers.JOBS.values()]}

@app.get('/api/installations/{job_id}')
def installation_status(job_id: str):
    if job_id not in providers.JOBS:
        raise HTTPException(404, 'Installation not found')
    return providers.JOBS[job_id].copy()

class HuggingFaceCredential(BaseModel):
    token: str = Field(min_length=8, max_length=512)

@app.get('/api/huggingface/token')
def huggingface_token_status():
    return {'configured': bool(get_token())}

@app.post('/api/huggingface/token')
def configure_huggingface_token(credentials: HuggingFaceCredential, request: Request):
    if not request.client or request.client.host not in ('127.0.0.1', '::1', 'localhost', 'testclient'):
        raise HTTPException(403, 'Local configuration only')
    token = credentials.token.strip()
    if not token.startswith('hf_'):
        raise HTTPException(422, 'Enter a Hugging Face access token starting with hf_')
    try:
        from huggingface_hub import hf_hub_download
        hf_hub_download(repo_id=providers.SPECS['pyannote']['repo'], filename='config.yaml', token=token)
    except Exception as exc:
        raise HTTPException(400, 'Token cannot access pyannote Community-1. Accept the model terms on Hugging Face and check the token.') from exc
    try:
        save_token(token)
    except Exception as exc:
        raise HTTPException(500, 'Could not save token to Windows Credential Manager.') from exc
    return {'configured': True}

@app.get('/api/health')
def health():
    return {"ok": True, "ffmpeg": bool(shutil.which('ffmpeg'))}

@app.get('/api/projects')
def projects():
    with database() as db:
        rows = db.execute("SELECT * FROM projects ORDER BY created_at DESC, rowid DESC").fetchall()
    return [serialize_project(r) for r in rows]

@app.post('/api/projects', status_code=201)
def create_project(name: str = Form(...), file: UploadFile = File(...)):
    suffix = Path(file.filename or '').suffix.lower()
    if suffix not in SUPPORTED:
        raise HTTPException(415, 'Choose an MP4, MKV, MOV, M4V or WebM video')
    if not shutil.which('ffprobe'):
        raise HTTPException(503, 'FFmpeg/ffprobe is not installed')
    pid = str(uuid.uuid4())
    path = ROOT / (pid + suffix)
    written = 0
    try:
        with path.open('wb') as out:
            while chunk := file.file.read(1024 * 1024):
                written += len(chunk)
                if written > MAX_UPLOAD:
                    raise HTTPException(413, 'Video exceeds 2 GB limit')
                out.write(chunk)
        probe = subprocess.run(['ffprobe', '-v', 'error', '-show_entries',
            'format=duration:stream=index,codec_type,channels:stream_tags=language,title',
            '-of', 'json', str(path)], capture_output=True, text=True, timeout=60)
        if probe.returncode:
            raise HTTPException(422, 'Cannot read this video')
        info = json.loads(probe.stdout)
        streams = [{"index": s['index'], "channels": s.get('channels', 1),
                    "language": s.get('tags', {}).get('language', 'und'),
                    "title": s.get('tags', {}).get('title', '')}
                   for s in info.get('streams', []) if s.get('codec_type') == 'audio']
        if not streams:
            raise HTTPException(422, 'This video has no audio track')
        duration = float(info.get('format', {}).get('duration', 0))
        with database() as db:
            db.execute("INSERT INTO projects(id,name,video_path,duration,audio_streams,audio_stream) VALUES(?,?,?,?,?,?)",
                (pid, name.strip()[:150] or file.filename, str(path), duration, json.dumps(streams), streams[0]['index']))
        return serialize_project(project_or_404(pid))
    except Exception:
        path.unlink(missing_ok=True)
        raise

@app.get('/api/projects/{pid}')
def get_project(pid: str):
    row = project_or_404(pid)
    with database() as db:
        segments = db.execute('SELECT * FROM segments WHERE project_id=? ORDER BY start,id', (pid,)).fetchall()
    return {**serialize_project(row), 'segments': [serialize_segment(s) for s in segments]}

@app.patch('/api/projects/{pid}/audio')
def choose_audio(pid: str, selection: Selection):
    project = project_or_404(pid)
    stream = next((s for s in json.loads(project['audio_streams']) if s['index'] == selection.audio_stream), None)
    if stream is None:
        raise HTTPException(422, 'Unknown audio stream')
    if selection.channel not in ('left','right','mix') or (selection.channel != 'mix' and stream['channels'] < 2):
        raise HTTPException(422, 'Invalid channel for this track')
    with database() as db:
        db.execute('UPDATE projects SET audio_stream=?,channel=? WHERE id=?', (selection.audio_stream, selection.channel, pid))
    return serialize_project(project_or_404(pid))

@app.get('/api/projects/{pid}/video')
def video(pid: str):
    project = project_or_404(pid)
    return FileResponse(project['video_path'], media_type='video/mp4')

@app.get('/api/projects/{pid}/preview')
def preview_video(pid: str):
    project = project_or_404(pid)
    output = ROOT / f"{pid}-{project['audio_stream']}-{project['channel']}-preview.mp4"
    if not output.exists():
        cmd = ['ffmpeg','-y','-v','error','-i',project['video_path'],
               '-map','0:v:0','-map',f"0:{project['audio_stream']}",
               '-c:v','libx264','-preset','veryfast','-c:a','aac','-ac','1']
        if project['channel'] != 'mix':
            cmd += ['-af', f"pan=mono|c0=c{'0' if project['channel']=='left' else '1'}"]
        cmd += ['-movflags','+faststart',str(output)]
        try:
            done = subprocess.run(cmd,capture_output=True,text=True,timeout=3600,cwd=ROOT)
        except subprocess.TimeoutExpired:
            output.unlink(missing_ok=True)
            raise HTTPException(504,'Video preview timed out')
        if done.returncode:
            output.unlink(missing_ok=True)
            raise HTTPException(422,'Cannot preview this video: '+done.stderr[-300:])
    return FileResponse(output,media_type='video/mp4')

@app.post('/api/projects/{pid}/segments', status_code=201)
def add_segment(pid: str, segment: SegmentInput):
    project_or_404(pid)
    if segment.end <= segment.start or (project_or_404(pid)['duration'] and segment.end > project_or_404(pid)['duration'] + .1):
        raise HTTPException(422, 'Line must fit within the video duration')
    sid = str(uuid.uuid4())
    with database() as db:
        db.execute('INSERT INTO segments(id,project_id,start,end,japanese,vietnamese,speaker,timing,flagged) VALUES(?,?,?,?,?,?,?,?,?)',
            (sid,pid,segment.start,segment.end,segment.japanese,segment.vietnamese,segment.speaker,json.dumps(segment.timing),int(segment.flagged)))
    return get_segment(pid,sid)

@app.get('/api/projects/{pid}/segments/{sid}')
def get_segment(pid: str, sid: str):
    project_or_404(pid)
    with database() as db:
        row = db.execute('SELECT * FROM segments WHERE project_id=? AND id=?',(pid,sid)).fetchone()
    if row is None:
        raise HTTPException(404, 'Segment not found')
    return serialize_segment(row)

@app.put('/api/projects/{pid}/segments/{sid}')
def update_segment(pid: str, sid: str, segment: SegmentInput):
    get_segment(pid,sid)
    if segment.end <= segment.start or (project_or_404(pid)['duration'] and segment.end > project_or_404(pid)['duration'] + .1):
        raise HTTPException(422, 'Line must fit within the video duration')
    with database() as db:
        db.execute('UPDATE segments SET start=?,end=?,japanese=?,vietnamese=?,speaker=?,timing=?,flagged=? WHERE project_id=? AND id=?',
            (segment.start,segment.end,segment.japanese,segment.vietnamese,segment.speaker,json.dumps(segment.timing),int(segment.flagged),pid,sid))
    return get_segment(pid,sid)

@app.delete('/api/projects/{pid}/segments/{sid}', status_code=204)
def delete_segment(pid: str, sid: str):
    get_segment(pid,sid)
    with database() as db:
        db.execute('DELETE FROM segments WHERE project_id=? AND id=?',(pid,sid))
    return Response(status_code=204)

@app.post('/api/projects/{pid}/process')
def process(pid: str, request: PipelineRequest):
    project = project_or_404(pid)
    if request.mode not in ('subtitle','verbatim') or request.vad not in OPTIONS['vad'] or request.diarization not in OPTIONS['diarization'] or request.translation not in OPTIONS['translation']:
        raise HTTPException(422, 'Unknown pipeline setting')
    worker = os.environ.get('KOTOBA_WORKER')
    if not worker:
        raise HTTPException(503, 'AI worker is not configured. Add transcript segments manually or configure KOTOBA_WORKER.')
    audio = ROOT / (pid + '-audio.wav')
    audio_map = f"0:{project['audio_stream']}"
    cmd = ['ffmpeg','-y','-v','error','-i',project['video_path'],'-map',audio_map]
    if project['channel'] != 'mix':
        cmd += ['-af', f"pan=mono|c0=c{'0' if project['channel']=='left' else '1'}"]
    cmd += ['-ac','1','-ar','16000','-c:a','pcm_s16le',str(audio)]
    done = subprocess.run(cmd,capture_output=True,text=True,timeout=3600)
    if done.returncode:
        raise HTTPException(422, 'Audio extraction failed: ' + done.stderr[-400:])
    # Worker reads one JSON request on stdin and returns {segments:[...]} on stdout.
    # No shell execution; worker executable is configured by the local operator.
    try:
        result = subprocess.run(
            [worker],
            input=json.dumps({'audio': str(audio), 'settings': request.model_dump()}),
            capture_output=True, text=True, encoding='utf-8', errors='replace',
            env={**os.environ, **({'HF_TOKEN': get_token()} if get_token() else {}), 'PYTHONIOENCODING': 'utf-8'}, timeout=7200,
        )
        if result.returncode:
            raise HTTPException(502, 'AI worker failed: ' + result.stderr[-400:])
        response = json.loads(result.stdout)
        validated = [SegmentInput.model_validate(s) for s in response['segments']]
        for segment in validated:
            if segment.end <= segment.start or (project['duration'] and segment.end > project['duration'] + .1):
                raise HTTPException(502, 'AI worker returned out-of-range timestamps')
            # Route malformed ruby and missing translation to review, without dropping the line.
            malformed = segment.japanese.count('[') != segment.japanese.count(']') or bool(re.search(r'\[\s*\]', segment.japanese))
            missing_translation = request.translation != 'none' and not segment.vietnamese.strip()
            incomplete_timing = not segment.timing or any('start' not in token or 'end' not in token for token in segment.timing)
            segment.flagged = segment.flagged or malformed or missing_translation or incomplete_timing
        with database() as db:
            db.execute('DELETE FROM segments WHERE project_id=?',(pid,))
            for s in validated:
                db.execute('INSERT INTO segments(id,project_id,start,end,japanese,vietnamese,speaker,timing,flagged) VALUES(?,?,?,?,?,?,?,?,?)',
                  (str(uuid.uuid4()),pid,s.start,s.end,s.japanese,s.vietnamese,s.speaker,json.dumps(s.timing),int(s.flagged)))
            db.execute("UPDATE projects SET status='complete' WHERE id=?",(pid,))
        return get_project(pid)
    except (KeyError, ValueError, json.JSONDecodeError) as exc:
        raise HTTPException(502, 'AI worker returned invalid segments') from exc

def plain(text: str):
    return re.sub(r'([々〆〇ヶ一-龯]+)\[([^\[\]]+)\]', r'\1', text)

def ass_escape(s: str):
    return s.replace('\\','\\\\').replace('{','\\{').replace('}','\\}').replace('\n','\\N')

def ass_time(seconds: float):
    ticks = max(0,round(seconds * 100))
    return f'{ticks//360000}:{ticks//6000%60:02}:{ticks//100%60:02}.{ticks%100:02}'

def ruby_line(s: str):
    # Ruby display uses a separate upper line, preserving legible Kanji baseline.
    return re.sub(r'([々〆〇ヶ一-龯]+)\[([^\[\]]+)\]', lambda m: ' ' * max(0,len(m.group(1))-1) + m.group(2), s).replace('[','').replace(']','')

def make_ass(segments):
    header = """[Script Info]
Title: Kotoba Studio
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080
WrapStyle: 2
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Japanese,Noto Sans CJK JP,62,&H00FFFFFF,&H0000D8FF,&H001D2335,&H80000000,0,0,0,0,100,100,0,0,1,3,1,2,80,80,142,1
Style: Ruby,Noto Sans CJK JP,33,&H00FFFFFF,&H0000D8FF,&H001D2335,&H80000000,0,0,0,0,100,100,0,0,1,2,1,2,80,80,212,1
Style: Vietnamese,Noto Sans,37,&H00FFFFFF,&H0000D8FF,&H001D2335,&H80000000,0,0,0,0,100,100,0,0,1,2,1,2,80,80,68,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    if os.name == 'nt':
        header = header.replace('Noto Sans CJK JP', 'Yu Gothic').replace('Noto Sans,37', 'Arial,37')
    lines = [header]
    for s in segments:
        start,end=ass_time(s['start']),ass_time(s['end'])
        japanese = ass_escape(plain(s['japanese']))
        # Karaoke syllable timing in ASS is applied when aligned tokens are available.
        timing=s['timing']
        if timing and all('start' in t and 'end' in t and 'text' in t for t in timing):
            japanese=''.join('{\\k'+str(max(1,round((t['end']-t['start'])*100)))+'}'+ass_escape(str(t['text'])) for t in timing)
        for style, content in [('Japanese',japanese),('Ruby',ass_escape(ruby_line(s['japanese']))),('Vietnamese',ass_escape(s['vietnamese']))]:
            if content.strip():
                lines.append(f'Dialogue: 0,{start},{end},{style},,0,0,0,,{content}\n')
    return ''.join(lines)

@app.get('/api/projects/{pid}/export/{format}')
def export(pid: str, format: str):
    data=get_project(pid)
    segments=data['segments']
    if format == 'json':
        payload=json.dumps({'project':data['name'],'duration':data['duration'],'segments':segments},ensure_ascii=False,indent=2).encode()
        return Response(payload,media_type='application/json',headers={'Content-Disposition':'attachment; filename="lesson.json"'})
    if format == 'ass':
        return Response(make_ass(segments).encode('utf-8-sig'),media_type='text/plain; charset=utf-8',headers={'Content-Disposition':'attachment; filename="subtitles.ass"'})
    if format == 'csv':
        buffer=io.StringIO()
        writer=csv.writer(buffer)
        writer.writerow(['Japanese','Reading','Vietnamese','Start (s)','End (s)'])
        for s in segments:
            writer.writerow([plain(s['japanese']),s['japanese'],s['vietnamese'],s['start'],s['end']])
        return Response(buffer.getvalue().encode('utf-8-sig'),media_type='text/csv; charset=utf-8',headers={'Content-Disposition':'attachment; filename="anki.csv"'})
    raise HTTPException(404,'Unknown export format')

@app.get('/api/projects/{pid}/render')
def render_video(pid: str):
    project = project_or_404(pid)
    segments = get_project(pid)['segments']
    if not segments:
        raise HTTPException(422, 'Add at least one dialogue line before rendering')
    subtitle = ROOT / (pid + '-subtitles.ass')
    output = ROOT / (pid + '-subtitled.mp4')
    subtitle.write_text(make_ass(segments), encoding='utf-8-sig')
    # Video is burned through libass; encoder prefers the local NVIDIA GPU.
    # Use a relative name to avoid Windows drive letters and backslashes in the ASS filter.
    filter_arg = 'ass=' + subtitle.name
    for encoder in ('h264_nvenc', 'libx264'):
        cmd = ['ffmpeg','-y','-v','error','-i',project['video_path'],
               '-map','0:v:0','-map',f"0:{project['audio_stream']}",'-vf',filter_arg,'-c:v',encoder,'-c:a','aac']
        if project['channel'] != 'mix':
            cmd += ['-af', f"pan=mono|c0=c{'0' if project['channel']=='left' else '1'}"]
        cmd += ['-movflags','+faststart',str(output)]
        try:
            done = subprocess.run(cmd,capture_output=True,text=True,timeout=3600,cwd=ROOT)
        except subprocess.TimeoutExpired:
            raise HTTPException(504, 'Rendering timed out')
        if done.returncode == 0:
            return FileResponse(output,media_type='video/mp4',filename='kotoba-lesson.mp4')
    raise HTTPException(500, 'Rendering failed: ' + done.stderr[-400:])
