from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import signal
import wave
import re
import shutil
import sqlite3
import subprocess
import tempfile
import uuid
import zipfile
import threading
import queue
import atexit
import time
from collections import deque
from pathlib import Path
from contextlib import contextmanager
from typing import Literal

from fastapi import FastAPI, File, Form, HTTPException, UploadFile, Request
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field
from . import providers
from .hf_credentials import get_token, save_token
from . import narration, dialogue
from importlib.metadata import version, PackageNotFoundError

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
      timing TEXT DEFAULT '[]',
      FOREIGN KEY(project_id) REFERENCES projects(id))""")
    segment_columns = {row['name'] for row in db.execute('PRAGMA table_info(segments)')}
    if 'alignment_status' not in segment_columns:
        db.execute("ALTER TABLE segments ADD COLUMN alignment_status TEXT NOT NULL DEFAULT 'legacy'")
    db.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    db.execute("""CREATE TABLE IF NOT EXISTS deletion_jobs (
      project_id TEXT PRIMARY KEY, state TEXT NOT NULL, error TEXT DEFAULT '',
      updated_at REAL NOT NULL DEFAULT 0)""")
    db.execute("""CREATE TABLE IF NOT EXISTS processing_jobs (
      id TEXT PRIMARY KEY, project_id TEXT NOT NULL, state TEXT NOT NULL,
      step TEXT NOT NULL, progress INTEGER NOT NULL DEFAULT 0, error TEXT DEFAULT '',
      settings TEXT NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP)""")
    db.execute("""CREATE TABLE IF NOT EXISTS job_metrics (
      job_id TEXT NOT NULL, stage TEXT NOT NULL, duration_ms REAL NOT NULL,
      metadata TEXT NOT NULL DEFAULT '{}', PRIMARY KEY(job_id,stage))""")
    db.execute("""CREATE TABLE IF NOT EXISTS narration_jobs (
      project_id TEXT PRIMARY KEY, state TEXT NOT NULL, step TEXT NOT NULL DEFAULT '',
      completed INTEGER NOT NULL DEFAULT 0, total INTEGER NOT NULL DEFAULT 0,
      error TEXT NOT NULL DEFAULT '', details TEXT NOT NULL DEFAULT '{}')""")
    db.execute("UPDATE narration_jobs SET state='interrupted' WHERE state IN ('queued','running','cancelling')")
    columns = {row['name'] for row in db.execute('PRAGMA table_info(processing_jobs)')}
    for column, definition in {'detail': "TEXT NOT NULL DEFAULT ''", 'completed': 'INTEGER NOT NULL DEFAULT 0',
                               'total': 'INTEGER NOT NULL DEFAULT 0', 'updated_at': 'REAL NOT NULL DEFAULT 0'}.items():
        if column not in columns:
            db.execute(f'ALTER TABLE processing_jobs ADD COLUMN {column} {definition}')
    db.execute("UPDATE processing_jobs SET state='interrupted',error='Application restarted; retry processing' WHERE state IN ('queued','running','cancelling')")

JOB_LOCK = threading.RLock()
PROCESS_SLOT = threading.Lock()  # One GPU pipeline at a time on the local machine.
RUNNING: dict[str, subprocess.Popen] = {}
CANCELLED: set[str] = set()
PERSISTENT_LOCK = threading.RLock()
PERSISTENT_PROCESS: subprocess.Popen | None = None
PERSISTENT_OUTPUT: queue.Queue = queue.Queue()
PERSISTENT_ERRORS: deque = deque(maxlen=30)
PERSISTENT_ACTIVE: str | None = None
PERSISTENT_READY = threading.Event()
NARRATION_LOCK = threading.Lock()
NARRATION_CPU_LOCK = threading.Lock()
NARRATION_CANCELLED: set[str] = set()

def job_row(job_id):
    with database() as db:
        row = db.execute('SELECT * FROM processing_jobs WHERE id=?', (job_id,)).fetchone()
    if row is None:
        raise HTTPException(404, 'Processing job not found')
    return dict(row)

def job_update(job_id, state, step, progress, error='', detail='', completed=0, total=0):
    with database() as db:
        db.execute('UPDATE processing_jobs SET state=?,step=?,progress=?,error=?,detail=?,completed=?,total=?,updated_at=? WHERE id=?',
                   (state,step,progress,error,detail,completed,total,time.time(),job_id))

def record_metric(job_id, stage, duration_ms, **metadata):
    with database() as db:
        db.execute('INSERT OR REPLACE INTO job_metrics(job_id,stage,duration_ms,metadata) VALUES(?,?,?,?)',
                   (job_id,stage,round(duration_ms,2),json.dumps(metadata)))

def terminate_tree(process):
    # Windows .cmd launchers and Nemotron create child processes.
    if os.name == 'nt':
        try:
            subprocess.run(['taskkill','/PID',str(process.pid),'/T','/F'],
                           capture_output=True,timeout=10,check=False)
        except (OSError,subprocess.TimeoutExpired):
            pass
        if process.poll() is None:
            process.kill()
    else:
        try:
            os.killpg(process.pid,signal.SIGKILL)
        except ProcessLookupError:
            pass


def _persistent_worker(worker, env):
    global PERSISTENT_PROCESS, PERSISTENT_OUTPUT
    with PERSISTENT_LOCK:
        if PERSISTENT_PROCESS is not None and PERSISTENT_PROCESS.poll() is None:
            return PERSISTENT_PROCESS
        PERSISTENT_OUTPUT = queue.Queue()
        output_queue=PERSISTENT_OUTPUT
        PERSISTENT_READY.clear()
        PERSISTENT_ERRORS.clear()
        process = subprocess.Popen([worker, '--persistent'], stdin=subprocess.PIPE,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   text=True, encoding='utf-8', errors='replace',
                                   env={**env, 'PYTHONIOENCODING':'utf-8'},
                                   bufsize=1, start_new_session=os.name!='nt')
        PERSISTENT_PROCESS = process

        def stdout_reader():
            for line in process.stdout:
                output_queue.put(line)
            output_queue.put(None)

        def stderr_reader():
            for line in process.stderr:
                line=line.rstrip()
                if line.startswith('KOTOBA_PROGRESS '):
                    try:
                        event=json.loads(line[len('KOTOBA_PROGRESS '):])
                        job_id=PERSISTENT_ACTIVE
                        if job_id and not job_id.startswith('realign-') and event['stage'] in {'startup','vad','diarization','ruby-model','asr','aligner-model','alignment','translation'}:
                            job_update(job_id,'running',event['stage'],max(20,min(89,int(event['progress']))),
                                       detail=str(event.get('detail',''))[:160],
                                       completed=max(0,int(event.get('completed',0))),
                                       total=max(0,int(event.get('total',0))))
                    except (KeyError,TypeError,ValueError,json.JSONDecodeError):
                        pass
                elif line.startswith('KOTOBA_METRIC '):
                    try:
                        event=json.loads(line[len('KOTOBA_METRIC '):])
                        job_id=PERSISTENT_ACTIVE
                        if job_id and not job_id.startswith('realign-') and event['stage'] in {'imports','audio_decode','vad','diarization','asr_load','asr','alignment_load','alignment','translation'}:
                            record_metric(job_id,event['stage'],float(event['duration_ms']),
                                          **{k:v for k,v in event.items() if k not in ('stage','duration_ms')})
                    except (KeyError,TypeError,ValueError,json.JSONDecodeError):
                        pass
                elif line == 'KOTOBA_READY':
                    PERSISTENT_READY.set()
                elif line:
                    PERSISTENT_ERRORS.append(line)
        threading.Thread(target=stdout_reader,daemon=True).start()
        threading.Thread(target=stderr_reader,daemon=True).start()
        return process


def _run_persistent_worker(job_id, worker, payload, env, timeout):
    global PERSISTENT_ACTIVE, PERSISTENT_PROCESS
    with PERSISTENT_LOCK:
        process=_persistent_worker(worker,env)
        if not PERSISTENT_READY.wait(timeout=120) or process.poll() is not None:
            terminate_tree(process)
            PERSISTENT_PROCESS=None
            raise RuntimeError('\n'.join(PERSISTENT_ERRORS)[-600:] or 'AI worker did not become ready')
        if job_id in CANCELLED:
            raise InterruptedError('Cancelled')
        PERSISTENT_ACTIVE=job_id
        PERSISTENT_ERRORS.clear()
        with JOB_LOCK:
            RUNNING[job_id]=process
        try:
            assert process.stdin is not None
            process.stdin.write(json.dumps(payload,ensure_ascii=False)+'\n')
            process.stdin.flush()
            try:
                line=PERSISTENT_OUTPUT.get(timeout=timeout)
            except queue.Empty as exc:
                raise RuntimeError('AI worker timed out') from exc
            if job_id in CANCELLED:
                raise InterruptedError('Cancelled')
            if line is None:
                raise RuntimeError('\n'.join(PERSISTENT_ERRORS)[-600:] or 'AI worker exited')
            reply=json.loads(line)
            if not reply['ok']:
                raise ValueError(reply.get('error','AI worker failed'))
            return json.dumps(reply['result'],ensure_ascii=False)
        except (BrokenPipeError,OSError,RuntimeError,InterruptedError,json.JSONDecodeError):
            terminate_tree(process)
            PERSISTENT_PROCESS=None
            raise
        except ValueError as exc:
            raise RuntimeError(str(exc)) from exc
        finally:
            with JOB_LOCK:
                RUNNING.pop(job_id,None)
            PERSISTENT_ACTIVE=None
            if process.poll() is not None:
                PERSISTENT_PROCESS=None


@atexit.register
def _stop_persistent_worker():
    if PERSISTENT_PROCESS is not None and PERSISTENT_PROCESS.poll() is None:
        terminate_tree(PERSISTENT_PROCESS)


@app.on_event('startup')
def _warm_worker_on_startup():
    if os.environ.get('KOTOBA_PERSISTENT_WORKER') == '1' and os.environ.get('KOTOBA_WORKER'):
        threading.Thread(target=_persistent_worker,
                         args=(os.environ['KOTOBA_WORKER'],dict(os.environ)),daemon=True).start()


def run_worker_step(job_id, worker, payload, env, timeout=7200):
    """Drain worker stderr while it runs; stdout remains a single JSON response."""
    if os.environ.get('KOTOBA_PERSISTENT_WORKER') == '1':
        return _run_persistent_worker(job_id,worker,payload,env,timeout)
    errors = deque(maxlen=30)
    with tempfile.TemporaryFile(mode='w+t', encoding='utf-8') as output:
        with JOB_LOCK:
            if job_id in CANCELLED:
                raise InterruptedError('Cancelled')
            process = subprocess.Popen([worker], stdin=subprocess.PIPE, stdout=output, stderr=subprocess.PIPE,
                                       text=True, encoding='utf-8', errors='replace', env=env,
                                       start_new_session=os.name!='nt')
            RUNNING[job_id] = process

        def read_stderr():
            assert process.stderr is not None
            for line in process.stderr:
                line = line.rstrip()
                if line.startswith('KOTOBA_PROGRESS '):
                    try:
                        event = json.loads(line[len('KOTOBA_PROGRESS '):])
                        stage = event['stage']
                        if stage not in {'startup','vad','diarization','ruby-model','asr','aligner-model','alignment','translation'}:
                            continue
                        with JOB_LOCK:
                            if job_id in CANCELLED:
                                continue
                            job_update(job_id,'running',stage,max(20,min(89,int(event['progress']))),
                                       detail=str(event.get('detail',''))[:160],
                                       completed=max(0,int(event.get('completed',0))),
                                       total=max(0,int(event.get('total',0))))
                    except (KeyError,TypeError,ValueError,json.JSONDecodeError):
                        pass
                elif line.startswith('KOTOBA_METRIC '):
                    try:
                        event = json.loads(line[len('KOTOBA_METRIC '):])
                        if event['stage'] in {'imports','audio_decode','vad','diarization','asr_load','asr','alignment_load','alignment','translation'}:
                            record_metric(job_id,event['stage'],float(event['duration_ms']),
                                          **{k:v for k,v in event.items() if k not in ('stage','duration_ms')})
                    except (KeyError,TypeError,ValueError,json.JSONDecodeError):
                        pass
                elif line:
                    errors.append(line)
        reader = threading.Thread(target=read_stderr, daemon=True)
        reader.start()
        try:
            assert process.stdin is not None
            process.stdin.write(json.dumps(payload))
            process.stdin.close()
            process.wait(timeout=timeout)
            reader.join(timeout=5)
            if job_id in CANCELLED:
                raise InterruptedError('Cancelled')
            if process.returncode:
                raise RuntimeError('\n'.join(errors)[-600:] or 'AI worker failed')
            output.seek(0)
            return output.read()
        except subprocess.TimeoutExpired as exc:
            terminate_tree(process); process.wait(); reader.join(timeout=5)
            raise RuntimeError('AI worker timed out') from exc
        except BrokenPipeError as exc:
            process.wait(); reader.join(timeout=5)
            if job_id in CANCELLED:
                raise InterruptedError('Cancelled') from exc
            raise RuntimeError('\n'.join(errors)[-600:] or 'AI worker exited before receiving input') from exc
        finally:
            with JOB_LOCK:
                RUNNING.pop(job_id,None)

def run_step(job_id, cmd, *, timeout, input_text=None, env=None):
    with JOB_LOCK:
        if job_id in CANCELLED:
            raise InterruptedError('Cancelled')
        process = subprocess.Popen(cmd, stdin=subprocess.PIPE if input_text is not None else None,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                   encoding='utf-8', errors='replace', env=env,
                                   start_new_session=os.name!='nt')
        RUNNING[job_id] = process
    try:
        output, errors = process.communicate(input=input_text, timeout=timeout)
        if job_id in CANCELLED:
            raise InterruptedError('Cancelled')
        if process.returncode:
            raise RuntimeError((errors or 'Process failed')[-500:])
        return output
    except subprocess.TimeoutExpired as exc:
        terminate_tree(process); process.communicate()
        raise RuntimeError('Processing timed out') from exc
    finally:
        with JOB_LOCK:
            RUNNING.pop(job_id, None)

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
    result.pop('flagged', None)  # Older databases may still have this retired column.
    if result['alignment_status'] == 'legacy' and not result['timing']:
        result['alignment_status'] = 'unaligned'
    return result

class SegmentInput(BaseModel):
    start: float = Field(ge=0)
    end: float = Field(gt=0)
    japanese: str = Field(min_length=1, max_length=2000)
    vietnamese: str = Field(default='', max_length=2000)
    speaker: str = Field(default='', max_length=80)
    timing: list[dict] = Field(default_factory=list)
    alignment_status: Literal['legacy','unaligned','aligned','partial','stale','failed'] = 'legacy'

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
    dialogue_separator: str = 'dialogue-separator'

DEFAULT_SETTINGS = StudioSettings()
OPTIONS = {'vad': {'firered', 'silero', 'webrtc'}, 'diarization': {'auto', 'nemotron', 'pyannote', 'disabled'},
           'asr': {'ruby'}, 'alignment': {'qwen-aligner'}, 'translation': {'local', 'none'},
           'dialogue_separator': {'dialogue-separator', 'dbs-bsrnn', 'bandit-v2'}}

@app.get('/api/settings')
def get_settings():
    with database() as db:
        row = db.execute("SELECT value FROM settings WHERE key='pipeline'").fetchone()
    return {**DEFAULT_SETTINGS.model_dump(), **json.loads(row['value'])} if row else DEFAULT_SETTINGS.model_dump()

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

@app.get('/api/diagnostics')
def diagnostics():
    import importlib.util
    disk = shutil.disk_usage(ROOT)
    result = {'ffmpeg': bool(shutil.which('ffmpeg')), 'ffprobe': bool(shutil.which('ffprobe')),
              'free_gb': round(disk.free / 1024**3, 1), 'worker': bool(os.environ.get('KOTOBA_WORKER')),
              'providers': {key: providers.status(ROOT,key)['state'] for key in providers.SPECS}}
    if importlib.util.find_spec('torch'):
        try:
            import torch
            result['cuda'] = torch.cuda.is_available()
            if result['cuda']:
                props = torch.cuda.get_device_properties(0)
                result['gpu'] = props.name
                result['vram_gb'] = round(props.total_memory / 1024**3, 1)
        except Exception as exc:
            result['cuda_error'] = str(exc)[:200]
    else:
        result['cuda'] = False
    return result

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

def _cleanup_project_files(pid: str):
    """Retry locked Windows media files after the player has unmounted."""
    for attempt in range(12):
        try:
            files = [p for pattern in (f'{pid}.*', f'{pid}-*')
                     for p in ROOT.glob(pattern) if p.is_file()]
            for path in files:
                path.unlink(missing_ok=True)
            shutil.rmtree(narration_folder(pid), ignore_errors=False) if narration_folder(pid).exists() else None
            with database() as db:
                db.execute("UPDATE deletion_jobs SET state='done',error='',updated_at=? WHERE project_id=?",
                           (time.time(),pid))
            return
        except OSError as exc:
            with database() as db:
                db.execute("UPDATE deletion_jobs SET state='pending',error=?,updated_at=? WHERE project_id=?",
                           (str(exc)[-300:],time.time(),pid))
            time.sleep(5)
    with database() as db:
        db.execute("UPDATE deletion_jobs SET state='failed',updated_at=? WHERE project_id=?",
                   (time.time(),pid))

@app.delete('/api/projects/{pid}', status_code=202)
def delete_project(pid: str):
    with JOB_LOCK:
        project_or_404(pid)
        with database() as db:
            active = db.execute("SELECT 1 FROM processing_jobs WHERE project_id=? AND state IN ('queued','running','cancelling')", (pid,)).fetchone()
            if active:
                raise HTTPException(409, 'Wait for processing to finish before deleting this lesson')
            dubbing = db.execute("SELECT 1 FROM narration_jobs WHERE project_id=? AND state IN ('queued','running','cancelling')",(pid,)).fetchone()
            if dubbing:
                raise HTTPException(409,'Wait for narration to finish before deleting this lesson')
            db.execute('DELETE FROM segments WHERE project_id=?', (pid,))
            db.execute('DELETE FROM job_metrics WHERE job_id IN (SELECT id FROM processing_jobs WHERE project_id=?)',(pid,))
            db.execute('DELETE FROM processing_jobs WHERE project_id=?', (pid,))
            db.execute('DELETE FROM narration_jobs WHERE project_id=?',(pid,))
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='subtitle_backups'").fetchone():
                db.execute('DELETE FROM subtitle_backups WHERE project_id=?', (pid,))
            db.execute('DELETE FROM projects WHERE id=?', (pid,))
            db.execute("INSERT OR REPLACE INTO deletion_jobs(project_id,state,error,updated_at) VALUES(?,'pending','',?)",
                       (pid,time.time()))
        threading.Thread(target=_cleanup_project_files,args=(pid,),daemon=True).start()
    return {'project_id':pid,'state':'pending'}

@app.get('/api/deletions/{pid}')
def deletion_status(pid: str):
    with database() as db:
        row = db.execute('SELECT * FROM deletion_jobs WHERE project_id=?', (pid,)).fetchone()
    if not row:
        raise HTTPException(404,'Deletion job not found')
    return dict(row)

@app.get('/api/projects/{pid}')
def get_project(pid: str):
    row = project_or_404(pid)
    with database() as db:
        segments = db.execute('SELECT * FROM segments WHERE project_id=? ORDER BY start,id', (pid,)).fetchall()
    return {**serialize_project(row), 'segments': [serialize_segment(s) for s in segments]}

def narration_snapshot(pid):
    with database() as db:
        project = db.execute('SELECT * FROM projects WHERE id=?',(pid,)).fetchone()
        if project is None:
            raise HTTPException(404,'Project not found')
        rows = db.execute('SELECT id,start,end,japanese,vietnamese FROM segments WHERE project_id=? ORDER BY start,id',(pid,)).fetchall()
    return dict(project), [dict(row) for row in rows]

def narration_version():
    try:
        return version('vieneu') if providers.status(ROOT, 'vieneu')['installed'] else None
    except PackageNotFoundError:
        return None

def narration_folder(pid):
    return ROOT / 'narration' / pid

def narration_separator():
    return get_settings()['dialogue_separator']

def narration_model_version(model, separator):
    # Keep existing DBS-TIGER narration fingerprints valid for older lessons.
    return model if separator == 'dialogue-separator' else f'{model}:{separator}'

@app.get('/api/projects/{pid}/narration')
def narration_status(pid: str):
    project, rows = narration_snapshot(pid)
    model = narration_version()
    separator = narration_separator()
    digest = narration.fingerprint(project,rows,narration_model_version(model or 'unavailable',separator))
    folder = narration_folder(pid)
    manifest = folder / (digest + '.json')
    with database() as db:
        job = db.execute('SELECT * FROM narration_jobs WHERE project_id=?',(pid,)).fetchone()
    if job and job['state'] in ('queued','running','cancelling'):
        return {'state':job['state'],'step':job['step'],'completed':job['completed'],
                'total':job['total'],'installed':bool(model) and providers.status(ROOT, separator)['installed']}
    stem = dialogue.stem_key(project,separator)
    stems_ready = all((folder / f'{stem}.{name}.m4a').is_file() for name in ('background','dialogue'))
    if manifest.is_file() and (folder / (digest + '.m4a')).is_file() and stems_ready:
        details = json.loads(manifest.read_text(encoding='utf-8'))
        return {'state':'ready','installed':bool(model) and providers.status(ROOT, separator)['installed'],**details}
    return {'state':('stale' if job and job['state']=='done' else job['state'] if job else 'missing'),
            'error':job['error'] if job else '', 'installed':bool(model) and providers.status(ROOT, separator)['installed']}

@app.post('/api/projects/{pid}/narration', status_code=202)
def start_narration(pid: str):
    project, rows = narration_snapshot(pid)
    if not any(row['vietnamese'].strip() for row in rows):
        raise HTTPException(422,'Translate at least one line before generating narration')
    model = narration_version()
    separator = narration_separator()
    if not model:
        raise HTTPException(503,'Install VieNeu-TTS in Settings first')
    if not providers.status(ROOT, separator)['installed']:
        raise HTTPException(503,'Install the dialogue separator in Settings first')
    with NARRATION_LOCK:
        with database() as db:
            db.execute('BEGIN IMMEDIATE')
            if db.execute("SELECT 1 FROM processing_jobs WHERE project_id=? AND state IN ('queued','running','cancelling')",(pid,)).fetchone():
                raise HTTPException(409,'Wait for subtitle processing to finish before generating narration')
            job = db.execute('SELECT state FROM narration_jobs WHERE project_id=?',(pid,)).fetchone()
            if job and job['state'] in ('queued','running','cancelling'):
                raise HTTPException(409,'Narration is already being generated')
            db.execute("INSERT OR REPLACE INTO narration_jobs(project_id,state,step,total) VALUES(?,'queued','queued',?)",
                       (pid,sum(bool(r['vietnamese'].strip()) for r in rows)))
        threading.Thread(target=_generate_narration,args=(pid,project,rows,narration_model_version(model,separator),separator),daemon=True).start()
    return {'state':'queued'}

@app.post('/api/projects/{pid}/narration/cancel')
def cancel_narration(pid: str):
    project_or_404(pid)
    with database() as db:
        db.execute('BEGIN IMMEDIATE')
        job=db.execute('SELECT state FROM narration_jobs WHERE project_id=?',(pid,)).fetchone()
        if not job or job['state'] not in ('queued','running'):
            raise HTTPException(409,'No narration generation is running')
        NARRATION_CANCELLED.add(pid)
        db.execute("UPDATE narration_jobs SET state='cancelling',step='cancelling' WHERE project_id=?",(pid,))
    return {'state':'cancelling'}

def _generate_narration(pid,project,rows,model,separator):
    folder = narration_folder(pid)
    def progress(completed,total,step):
        if pid in NARRATION_CANCELLED:
            return
        with database() as db:
            db.execute("UPDATE narration_jobs SET state='running',step=?,completed=?,total=? WHERE project_id=?",
                       (step,completed,total,pid))
    try:
        with NARRATION_CPU_LOCK:  # CPU ONNX instance is shared; do not run two projects simultaneously.
            output, details = narration.build_track(project,rows,folder,model,progress,
                                                     lambda: pid in NARRATION_CANCELLED or not project_exists(pid))
            with PROCESS_SLOT:
                dialogue.separate(project,folder,providers.model_path(ROOT,separator),
                    lambda done,total:progress(done,total,'separating'),
                    lambda:pid in NARRATION_CANCELLED or not project_exists(pid), provider=separator)
            if pid in NARRATION_CANCELLED:
                raise InterruptedError('Narration cancelled')
            latest_project,latest_rows = narration_snapshot(pid)
            if (narration_separator()!=separator or
                narration.fingerprint(latest_project,latest_rows,model) != details['fingerprint']):
                raise RuntimeError('Translations or audio changed; generate narration again')
            digest = details['fingerprint']
            output.replace(folder / (digest + '.m4a'))
            temp_manifest = folder / (digest + '.working.json')
            temp_manifest.write_text(json.dumps(details),encoding='utf-8')
            temp_manifest.replace(folder / (digest + '.json'))
            with database() as db:
                db.execute("UPDATE narration_jobs SET state='done',step='complete',completed=?,total=?,details=?,error='' WHERE project_id=?",
                           (details['completed'],details['total'],json.dumps(details),pid))
    except InterruptedError:
        with database() as db:
            db.execute("UPDATE narration_jobs SET state='cancelled',step='cancelled' WHERE project_id=?",(pid,))
    except Exception as exc:
        with database() as db:
            db.execute("UPDATE narration_jobs SET state='failed',step='failed',error=? WHERE project_id=?",(str(exc)[-500:],pid))
    finally:
        NARRATION_CANCELLED.discard(pid)
        for path in folder.glob('*.working.*'):
            path.unlink(missing_ok=True)

def project_exists(pid):
    with database() as db:
        return db.execute('SELECT 1 FROM projects WHERE id=?',(pid,)).fetchone() is not None

@app.get('/api/projects/{pid}/narration/audio')
def narration_audio(pid: str):
    status = narration_status(pid)
    if status['state'] != 'ready':
        raise HTTPException(404,'Narration is not ready for the current translation')
    return FileResponse(narration_folder(pid)/(status['fingerprint']+'.m4a'),media_type='audio/mp4')

@app.get('/api/projects/{pid}/narration/stems/{kind}')
def narration_stem(pid: str, kind: Literal['background','dialogue']):
    if narration_status(pid)['state'] != 'ready':
        raise HTTPException(404,'Narration stems are not ready')
    project, _ = narration_snapshot(pid)
    return FileResponse(narration_folder(pid)/f'{dialogue.stem_key(project,narration_separator())}.{kind}.m4a',media_type='audio/mp4')

def require_idle_project(db,pid):
    db.execute('BEGIN IMMEDIATE')
    if db.execute("SELECT 1 FROM processing_jobs WHERE project_id=? AND state IN ('queued','running','cancelling')",(pid,)).fetchone():
        raise HTTPException(409,'Wait for processing to finish before changing this lesson')


@app.patch('/api/projects/{pid}/audio')
def choose_audio(pid: str, selection: Selection):
    project = project_or_404(pid)
    stream = next((s for s in json.loads(project['audio_streams']) if s['index'] == selection.audio_stream), None)
    if stream is None:
        raise HTTPException(422, 'Unknown audio stream')
    if selection.channel not in ('left','right','mix') or (selection.channel != 'mix' and stream['channels'] < 2):
        raise HTTPException(422, 'Invalid channel for this track')
    with database() as db:
        require_idle_project(db,pid)
        db.execute('UPDATE projects SET audio_stream=?,channel=? WHERE id=?', (selection.audio_stream, selection.channel, pid))
        if selection.audio_stream != project['audio_stream'] or selection.channel != project['channel']:
            db.execute("UPDATE segments SET timing='[]',alignment_status='stale' WHERE project_id=?",(pid,))
    return serialize_project(project_or_404(pid))

@app.get('/api/projects/{pid}/video')
def video(pid: str):
    project = project_or_404(pid)
    return FileResponse(project['video_path'], media_type='video/mp4')

MEDIA_LOCKS: dict[str, threading.Lock] = {}
MEDIA_LOCKS_GUARD = threading.Lock()

def media_lock(key: str) -> threading.Lock:
    with MEDIA_LOCKS_GUARD:
        return MEDIA_LOCKS.setdefault(key, threading.Lock())

POSTER_LOCK = threading.Lock()

@app.get('/api/projects/{pid}/poster')
def video_poster(pid: str):
    project = project_or_404(pid)
    poster = ROOT / f'{pid}-poster.jpg'
    with POSTER_LOCK:
        if not poster.exists():
            temporary = ROOT / f'{pid}-poster.partial.jpg'
            try:
                result = subprocess.run(['ffmpeg','-y','-v','error','-i',project['video_path'],
                     '-map','0:v:0','-frames:v','1','-vf','scale=960:-2',str(temporary)],
                     capture_output=True,text=True,timeout=30)
                if result.returncode or not temporary.exists():
                    raise HTTPException(422,'Cannot create video thumbnail')
                project_or_404(pid)
                os.replace(temporary,poster)
            finally:
                temporary.unlink(missing_ok=True)
    return FileResponse(poster,media_type='image/jpeg')

def browser_ready_video(project):
    path = Path(project['video_path'])
    audio_streams = json.loads(project['audio_streams'])
    if path.suffix.lower() not in ('.mp4','.m4v') or len(audio_streams)!=1 or project['channel']!='mix':
        return False
    probe = subprocess.run(['ffprobe','-v','error','-show_entries','stream=index,codec_type,codec_name,pix_fmt',
                            '-of','json',str(path)],capture_output=True,text=True,timeout=15)
    if probe.returncode:
        return False
    streams=json.loads(probe.stdout).get('streams',[])
    video=next((s for s in streams if s.get('codec_type')=='video'),{})
    audio=next((s for s in streams if s.get('index')==project['audio_stream']),{})
    return video.get('codec_name')=='h264' and video.get('pix_fmt') in ('yuv420p','yuvj420p') and audio.get('codec_name')=='aac'

@app.get('/api/projects/{pid}/preview')
def preview_video(pid: str):
    project = project_or_404(pid)
    if browser_ready_video(project):
        return FileResponse(project['video_path'],media_type='video/mp4')
    output = ROOT / f"{pid}-{project['audio_stream']}-{project['channel']}-preview.mp4"
    with media_lock(pid + '-preview'):
        if not output.exists():
            temporary = ROOT / f"{pid}-{project['audio_stream']}-{project['channel']}-preview.partial.mp4"
            cmd = ['ffmpeg','-y','-v','error','-i',project['video_path'],
                   '-map','0:v:0','-map',f"0:{project['audio_stream']}",
                   '-c:v','libx264','-preset','veryfast','-c:a','aac','-ac','1']
            if project['channel'] != 'mix':
                cmd += ['-af', f"pan=mono|c0=c{'0' if project['channel']=='left' else '1'}"]
            cmd += ['-movflags','+faststart',str(temporary)]
            try:
                probe=subprocess.run(['ffprobe','-v','error','-select_streams','v:0','-show_entries',
                    'stream=codec_name,pix_fmt','-of','json',project['video_path']],capture_output=True,text=True,timeout=15)
                streams=json.loads(probe.stdout).get('streams',[]) if probe.returncode==0 else []
                stream=streams[0] if streams else {}
                encoders=['copy'] if stream.get('codec_name')=='h264' and stream.get('pix_fmt') in ('yuv420p','yuvj420p') else []
                for encoder in [*encoders,'h264_nvenc','libx264']:
                    attempt=cmd.copy()
                    i=attempt.index('-c:v')+1
                    attempt[i:i+3]=[encoder] if encoder!='libx264' else ['libx264','-preset','ultrafast']
                    if encoder != 'copy':
                        attempt[i-1:i-1]=['-vf','scale=min(1280\\,iw):-2']
                    done=subprocess.run(attempt,capture_output=True,text=True,timeout=3600,cwd=ROOT)
                    if done.returncode==0:
                        break
                if done.returncode:
                    raise HTTPException(422,'Cannot preview this video: '+done.stderr[-300:])
                project_or_404(pid)
                os.replace(temporary,output)
            except subprocess.TimeoutExpired:
                raise HTTPException(504,'Video preview timed out')
            finally:
                temporary.unlink(missing_ok=True)
    return FileResponse(output,media_type='video/mp4')

@app.post('/api/projects/{pid}/segments', status_code=201)
def add_segment(pid: str, segment: SegmentInput):
    project_or_404(pid)
    if segment.end <= segment.start or (project_or_404(pid)['duration'] and segment.end > project_or_404(pid)['duration'] + .1):
        raise HTTPException(422, 'Line must fit within the video duration')
    sid = str(uuid.uuid4())
    try:
        json.dumps(segment.timing,allow_nan=False)
    except ValueError as exc:
        raise HTTPException(422,'Timing must contain finite values') from exc
    with database() as db:
        require_idle_project(db,pid)
        db.execute('INSERT INTO segments(id,project_id,start,end,japanese,vietnamese,speaker,timing) VALUES(?,?,?,?,?,?,?,?)',
            (sid,pid,segment.start,segment.end,segment.japanese,segment.vietnamese,segment.speaker,json.dumps(segment.timing)))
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
    old = get_segment(pid,sid)
    if segment.end <= segment.start or (project_or_404(pid)['duration'] and segment.end > project_or_404(pid)['duration'] + .1):
        raise HTTPException(422, 'Line must fit within the video duration')
    changed = old['japanese'] != segment.japanese or old['start'] != segment.start or old['end'] != segment.end
    timing = [] if changed else old['timing']
    status = 'stale' if changed else old['alignment_status']
    with database() as db:
        require_idle_project(db,pid)
        db.execute('UPDATE segments SET start=?,end=?,japanese=?,vietnamese=?,speaker=?,timing=?,alignment_status=? WHERE project_id=? AND id=?',
            (segment.start,segment.end,segment.japanese,segment.vietnamese,segment.speaker,json.dumps(timing),status,pid,sid))
    return get_segment(pid,sid)

def cached_audio(project, job_id=None):
    pid=project['id']
    audio=ROOT / f"{pid}-{project['audio_stream']}-{project['channel']}-audio.wav"
    if audio.exists() and audio.stat().st_mtime_ns>=Path(project['video_path']).stat().st_mtime_ns:
        try:
            with wave.open(str(audio),'rb') as cached:
                if (cached.getframerate(),cached.getnchannels(),cached.getsampwidth())==(16000,1,2) and cached.getnframes()>0:
                    cached.setpos(cached.getnframes()-1)
                    if len(cached.readframes(1))==2:
                        return audio, True
        except (OSError,EOFError,wave.Error):
            pass
    temporary=audio.with_name(audio.stem+'-partial.wav')
    cmd=['ffmpeg','-y','-v','error','-i',project['video_path'],'-map',f"0:{project['audio_stream']}"]
    if project['channel'] != 'mix':
        cmd += ['-af',f"pan=mono|c0=c{'0' if project['channel']=='left' else '1'}"]
    cmd += ['-ac','1','-ar','16000','-c:a','pcm_s16le',str(temporary)]
    try:
        if job_id is not None:
            run_step(job_id,cmd,timeout=3600)
        else:
            result=subprocess.run(cmd,capture_output=True,text=True,timeout=3600)
            if result.returncode:
                raise HTTPException(422,'Audio extraction failed: '+result.stderr[-300:])
        project_or_404(pid)
        os.replace(temporary,audio)
    finally:
        temporary.unlink(missing_ok=True)
    return audio, False


@app.post('/api/projects/{pid}/segments/{sid}/realign')
def realign_segment(pid: str, sid: str):
    if not PROCESS_SLOT.acquire(blocking=False):
        raise HTTPException(409, 'GPU is busy; retry after processing completes')
    try:
        return _realign_segment(pid, sid)
    finally:
        PROCESS_SLOT.release()


def _realign_segment(pid: str, sid: str):
    project=project_or_404(pid)
    segment=get_segment(pid,sid)
    worker=os.environ.get('KOTOBA_WORKER')
    if not worker:
        raise HTTPException(503,'AI worker is not configured')
    try:
        audio,_=cached_audio(project)
        payload={'action':'align','audio':str(audio),'start':segment['start'],'end':segment['end'],
                 'japanese':segment['japanese'],'settings':{}}
        try:
            stdout=run_worker_step('realign-'+str(uuid.uuid4()),worker,payload,
                                   {**os.environ,'PYTHONIOENCODING':'utf-8'},timeout=600)
        except RuntimeError as exc:
            raise HTTPException(502,'Alignment failed: '+str(exc)[-300:]) from exc
        timing=json.loads(stdout)['timing']
        from .timing import map_tokens, timing_quality
        if timing and any('char_start' not in t and 'status' not in t for t in timing):
            timing=map_tokens(segment['japanese'],[{'text':t['text'],'start_time':t['start']-segment['start'],
                'end_time':t['end']-segment['start']} for t in timing],segment['start'],segment['end'])
        status=timing_quality(segment['japanese'],segment['start'],segment['end'],timing)
        if status == 'failed':
            raise HTTPException(502,'Aligner returned invalid word timestamps')
        with database() as db:
            changed = db.execute("""UPDATE segments SET timing=?,alignment_status=?
                WHERE project_id=? AND id=? AND japanese=? AND start=? AND end=?
                AND EXISTS (SELECT 1 FROM projects WHERE id=? AND audio_stream=? AND channel=?)""",
                (json.dumps(timing),status,pid,sid,segment['japanese'],segment['start'],segment['end'],
                 pid,project['audio_stream'],project['channel']))
            if changed.rowcount != 1:
                raise HTTPException(409, 'Subtitle or audio changed during alignment')
        return get_segment(pid,sid)
    except (TypeError,ValueError,KeyError,json.JSONDecodeError) as exc:
        raise HTTPException(502,'Aligner returned invalid data') from exc
    except subprocess.TimeoutExpired as exc:
        raise HTTPException(504,'Alignment timed out') from exc

@app.delete('/api/projects/{pid}/segments/{sid}', status_code=204)
def delete_segment(pid: str, sid: str):
    get_segment(pid,sid)
    with database() as db:
        require_idle_project(db,pid)
        db.execute('DELETE FROM segments WHERE project_id=? AND id=?',(pid,sid))
    return Response(status_code=204)

@app.post('/api/projects/{pid}/process', status_code=202)
def process(pid: str, request: PipelineRequest):
    project = project_or_404(pid)
    if request.mode not in ('subtitle','verbatim') or request.vad not in OPTIONS['vad'] or request.diarization not in OPTIONS['diarization'] or request.translation not in OPTIONS['translation']:
        raise HTTPException(422, 'Unknown pipeline setting')
    worker = os.environ.get('KOTOBA_WORKER')
    if not worker:
        raise HTTPException(503, 'AI worker is not configured. Add transcript segments manually or configure KOTOBA_WORKER.')
    with JOB_LOCK:
        with database() as db:
            db.execute('BEGIN IMMEDIATE')
            existing = db.execute("SELECT id FROM processing_jobs WHERE project_id=? AND state IN ('queued','running','cancelling')", (pid,)).fetchone()
            if existing:
                raise HTTPException(409, 'This video is already processing')
            job_id = str(uuid.uuid4())
            db.execute('INSERT INTO processing_jobs(id,project_id,state,step,settings) VALUES(?,?,?,?,?)',
                       (job_id,pid,'queued','queued',request.model_dump_json()))
        threading.Thread(target=_process_job, args=(job_id,pid,request,worker), daemon=True).start()
    return job_row(job_id)

@app.get('/api/projects/{pid}/jobs')
def project_jobs(pid: str):
    project_or_404(pid)
    with database() as db:
        return [dict(r) for r in db.execute('SELECT * FROM processing_jobs WHERE project_id=? ORDER BY created_at DESC,rowid DESC LIMIT 10',(pid,))]

@app.get('/api/projects/{pid}/jobs/{job_id}')
def processing_status(pid: str, job_id: str):
    row = job_row(job_id)
    if row['project_id'] != pid:
        raise HTTPException(404, 'Processing job not found')
    return row

@app.get('/api/projects/{pid}/jobs/{job_id}/metrics')
def processing_metrics(pid: str, job_id: str):
    processing_status(pid,job_id)
    with database() as db:
        rows = db.execute('SELECT stage,duration_ms,metadata FROM job_metrics WHERE job_id=? ORDER BY rowid',(job_id,)).fetchall()
        project = project_or_404(pid)
    stages=[{'stage':r['stage'],'duration_ms':r['duration_ms'],**json.loads(r['metadata'])} for r in rows]
    total=next((r['duration_ms'] for r in stages if r['stage']=='job_total'),sum(r['duration_ms'] for r in stages if r['stage'] in ('audio_extraction','worker_total')))
    duration=project['duration'] or 0
    return {'job_id':job_id,'audio_duration_sec':duration,'total_measured_ms':round(total,2),
            'rtf':round(total/1000/duration,3) if duration else None,'stages':stages}

@app.post('/api/projects/{pid}/jobs/{job_id}/cancel')
def cancel_job(pid: str, job_id: str):
    with JOB_LOCK:
        row = processing_status(pid, job_id)
        if row['state'] not in ('queued','running','cancelling') or row['step']=='saving':
            raise HTTPException(409, 'Job is already finished or committing results')
        CANCELLED.add(job_id)
        process = RUNNING.get(job_id)
        if process:
            terminate_tree(process)
        job_update(job_id,'cancelling',row['step'],row['progress'])
    return job_row(job_id)

@contextmanager
def sample_resources(job_id):
    stop=threading.Event()
    samples=[]
    cpu_samples=[]
    smi=shutil.which('nvidia-smi')
    try:
        import psutil
    except ImportError:
        psutil=None
    def collect():
        seen={}
        while not stop.is_set():
            if smi:
                try:
                    result=subprocess.run([smi,'--query-gpu=utilization.gpu,memory.used,memory.total',
                        '--format=csv,noheader,nounits'],capture_output=True,text=True,timeout=2)
                    rows=[tuple(float(value.strip()) for value in line.split(',')) for line in result.stdout.splitlines()]
                    if rows:
                        samples.append(max(rows,key=lambda row:row[1]))
                except (OSError,ValueError,subprocess.TimeoutExpired):
                    pass
            if psutil:
                try:
                    process=RUNNING.get(job_id)
                    if process:
                        root=psutil.Process(process.pid)
                        processes=[root,*root.children(recursive=True)]
                        cpu=0;ram=0
                        for proc in processes:
                            try:
                                current=seen.setdefault(proc.pid,proc)
                                cpu+=current.cpu_percent(None)
                                ram+=current.memory_info().rss
                            except psutil.Error:
                                pass
                        cpu_samples.append((cpu/max(1,psutil.cpu_count() or 1),ram/1024**2))
                except psutil.Error:
                    pass
            stop.wait(2)
    thread=threading.Thread(target=collect,daemon=True)
    if smi or psutil:
        thread.start()
    try:
        yield
    finally:
        stop.set()
        if thread.is_alive():
            thread.join(timeout=3)
        metadata={}
        if samples:
            metadata.update(gpu_samples=len(samples),gpu_utilization_avg=round(sum(s[0] for s in samples)/len(samples),1),
                            peak_vram_mb=max(s[1] for s in samples),total_vram_mb=max(s[2] for s in samples))
        if cpu_samples:
            metadata.update(cpu_samples=len(cpu_samples),worker_cpu_avg=round(sum(s[0] for s in cpu_samples)/len(cpu_samples),1),
                            worker_peak_ram_mb=round(max(s[1] for s in cpu_samples),1))
        if metadata:
            record_metric(job_id,'resources',0,**metadata)


def _process_job(job_id: str, pid: str, request: PipelineRequest, worker: str):
    try:
        with PROCESS_SLOT:
            if job_id in CANCELLED:
                raise InterruptedError('Cancelled')
            with sample_resources(job_id):
                _process_job_inner(job_id,pid,request,worker)
            job_update(job_id,'done','complete',100)
    except InterruptedError:
        job_update(job_id,'cancelled','cancelled',0)
    except Exception as exc:
        job_update(job_id,'failed','failed',0,str(exc)[-600:])
    finally:
        with JOB_LOCK:
            CANCELLED.discard(job_id)

def _process_job_inner(job_id: str, pid: str, request: PipelineRequest, worker: str):
    job_started=time.perf_counter()
    project = project_or_404(pid)
    job_update(job_id,'running','audio',5)
    audio_started=time.perf_counter()
    audio,cache_hit=cached_audio(project,job_id)
    record_metric(job_id,'audio_extraction',(time.perf_counter()-audio_started)*1000,cache_hit=cache_hit)
    job_update(job_id,'running','transcription',20)
    # Worker reads one JSON request on stdin and returns {segments:[...]} on stdout.
    # No shell execution; worker executable is configured by the local operator.
    try:
        worker_started=time.perf_counter()
        output = run_worker_step(job_id,worker,{'audio': str(audio), 'settings': request.model_dump()},
            env={**os.environ, **({'HF_TOKEN': get_token()} if get_token() else {}), 'PYTHONIOENCODING': 'utf-8'})
        record_metric(job_id,'worker_total',(time.perf_counter()-worker_started)*1000)
        with JOB_LOCK:
            if job_id in CANCELLED:
                raise InterruptedError('Cancelled')
            job_update(job_id,'running','saving',90)
        saving_started=time.perf_counter()
        response = json.loads(output)
        validated = [SegmentInput.model_validate(s) for s in response['segments']]
        from .timing import timing_quality
        for segment in validated:
            if segment.end <= segment.start or (project['duration'] and segment.end > project['duration'] + .1):
                raise HTTPException(502, 'AI worker returned out-of-range timestamps')
            quality=timing_quality(segment.japanese,segment.start,segment.end,segment.timing)
            if segment.alignment_status not in ('legacy','stale'):
                segment.alignment_status=quality
            if quality=='failed' and segment.alignment_status not in ('legacy','stale'):
                segment.timing=[]
        with database() as db:
            if job_id in CANCELLED:
                raise InterruptedError('Cancelled')
            selection=db.execute('SELECT audio_stream,channel FROM projects WHERE id=?',(pid,)).fetchone()
            if selection is None or (selection['audio_stream'],selection['channel']) != (project['audio_stream'],project['channel']):
                raise HTTPException(409,'Audio changed during processing')
            db.execute('DELETE FROM segments WHERE project_id=?',(pid,))
            for s in validated:
                db.execute('INSERT INTO segments(id,project_id,start,end,japanese,vietnamese,speaker,timing,alignment_status) VALUES(?,?,?,?,?,?,?,?,?)',
                  (str(uuid.uuid4()),pid,s.start,s.end,s.japanese,s.vietnamese,s.speaker,json.dumps(s.timing),s.alignment_status))
            db.execute("UPDATE projects SET status='complete' WHERE id=?",(pid,))
        try:
            audio.with_suffix('.checkpoint.json').unlink(missing_ok=True)
        except OSError:
            pass  # Results are already committed; cleanup must not report a failed job.
        record_metric(job_id,'saving',(time.perf_counter()-saving_started)*1000)
        record_metric(job_id,'job_total',(time.perf_counter()-job_started)*1000)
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

def ass_ruby_events(s, start, end):
    """Position each reading above its own kanji span, without whitespace alignment."""
    clean = plain(s['japanese'])
    spans = list(re.finditer(r'([々〆〇ヶ一-龯]+)\[([^\[\]]+)\]', s['japanese']))
    if not spans:
        return []
    # ASS glyph metrics vary by font; centre each overlay by its share of text width.
    # Keep a fixed 1920px script canvas so libass and the preview use the same frame.
    width = sum(1 if ord(ch) < 128 else 2 for ch in clean)
    origin = 960 - width * 31 / 2
    events = []
    for match in spans:
        prefix = plain(s['japanese'][:match.start()])
        preceding = sum(1 if ord(ch) < 128 else 2 for ch in prefix)
        span_width = len(match.group(1)) * 2
        x = round(origin + (preceding + span_width / 2) * 31)
        x = max(80, min(1840, x))
        reading = ass_escape(match.group(2))
        begin=len(plain(s['japanese'][:match.start()]))
        finish=begin+len(match.group(1))
        tokens=[t for t in s['timing'] if t.get('status') in ('aligned','partial') and
                t.get('char_start',10**9)<finish and t.get('char_end',-1)>begin]
        if tokens and s.get('alignment_status') not in ('stale','legacy'):
            a=min(t['start'] for t in tokens);b=max(t['end'] for t in tokens)
            delay=max(0,round((a-s['start'])*100))
            length=max(1,round((b-a)*100))
            reading=f'{{\\1c&H0000D8FF&\\2c&H00FFFFFF&\\k{delay}}}{{\\kf{length}}}{reading}'
        events.append(f'Dialogue: 1,{start},{end},Ruby,,0,0,0,,{{\\an2\\pos({x},868)}}{reading}\n')
    return events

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
        from .timing import renderable_timing, display_cues, translation_parts
        timing=renderable_timing(s['japanese'],s['start'],s['end'],s['timing'],s.get('alignment_status','legacy'))
        display=display_cues(s['japanese'],s['start'],s['end'],timing)
        for part,translated in zip(display,translation_parts(display,s['vietnamese'])):
            a,b=ass_time(part['start']),ass_time(part['end'])
            if translated.strip():
                lines.append(f'Dialogue: 0,{a},{b},Vietnamese,,0,0,0,,{ass_escape(translated)}\n')
            japanese = ass_escape(plain(part['japanese']))
            aligned=[t for t in part['timing'] if t.get('status') in ('aligned','partial') and
                     isinstance(t.get('char_start'),int) and isinstance(t.get('char_end'),int)]
            if aligned:
                pieces=[];cursor=part['start'];position=0;clean=plain(part['japanese'])
                for token in aligned:
                    left,right=token['char_start'],token['char_end']
                    if left<position or right>len(clean) or right<=left:continue
                    prefix=ass_escape(clean[position:left])
                    if position:pieces.append(prefix)
                    gap=max(0,round((token['start']-cursor)*100))
                    if gap:pieces.append('{\\k'+str(gap)+'}')
                    pieces.append('{\\kf'+str(max(1,round((token['end']-token['start'])*100)))+'}'+(prefix if not position else '')+ass_escape(clean[left:right]))
                    position=right;cursor=token['end']
                pieces.append(ass_escape(clean[position:]))
                japanese='{\\1c&H0000D8FF&\\2c&H00FFFFFF&}'+''.join(pieces)
            if japanese.strip():
                lines.append(f'Dialogue: 0,{a},{b},Japanese,,0,0,0,,{japanese}\n')
            lines.extend(ass_ruby_events({**part,'alignment_status':'aligned' if timing else 'failed'},a,b))
    return ''.join(lines)

def anki_rows(pid, segments, with_audio=False):
    rows=[]
    for s in segments:
        from .timing import renderable_timing
        timing=renderable_timing(s['japanese'],s['start'],s['end'],s['timing'],s.get('alignment_status','legacy'))
        words=list(re.finditer(r'([々〆〇ヶ一-龯]+)\[([^\[\]]+)\]',s['japanese']))
        for match in words or [None]:
            word=match.group(1) if match else plain(s['japanese'])
            reading=match.group(2) if match else ''
            left=len(plain(s['japanese'][:match.start()])) if match else 0
            right=left+len(word)
            tokens=[t for t in timing if t.get('status') in ('aligned','partial') and t['char_start']<right and t['char_end']>left]
            start=max(s['start'],min((t['start'] for t in tokens),default=s['start']))
            end=min(s['end'],max((t['end'] for t in tokens),default=s['end']))
            filename=f'kotoba-{pid}-{len(rows)+1:05}.mp3'
            rows.append([word,reading,plain(s['japanese']),s['vietnamese'],start,end,
                         f'/api/projects/{pid}/video#t={start}',f'[sound:{filename}]' if with_audio else ''])
    return rows

def anki_csv(rows):
    buffer=io.StringIO()
    writer=csv.writer(buffer)
    writer.writerow(['Word','Reading','Sentence','Vietnamese','Start (s)','End (s)','Video URL','Audio'])
    writer.writerows(rows)
    return buffer.getvalue().encode('utf-8-sig')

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
        return Response(anki_csv(anki_rows(pid,segments)),media_type='text/csv; charset=utf-8',headers={'Content-Disposition':'attachment; filename="anki.csv"'})
    if format == 'anki':
        if not shutil.which('ffmpeg'):
            raise HTTPException(503,'FFmpeg is required for Anki audio')
        rows=anki_rows(pid,segments,with_audio=True)
        project=project_or_404(pid)
        archive=io.BytesIO()
        with zipfile.ZipFile(archive,'w',compression=zipfile.ZIP_DEFLATED) as bundle:
            bundle.writestr('anki.csv',anki_csv(rows))
            for index,row in enumerate(rows):
                clip_start=max(0,float(row[4])-.15)
                clip_duration=max(.25,float(row[5])-clip_start+.15)
                cmd=['ffmpeg','-v','error','-ss',str(clip_start),'-i',project['video_path'],
                     '-map',f"0:{project['audio_stream']}",'-t',str(clip_duration)]
                if project['channel'] != 'mix':
                    cmd += ['-af',f"pan=mono|c0=c{'0' if project['channel']=='left' else '1'}"]
                cmd += ['-ac','1','-c:a','libmp3lame','-f','mp3','pipe:1']
                clip=subprocess.run(cmd,capture_output=True,timeout=120)
                if clip.returncode:
                    raise HTTPException(500,'Could not export audio clip')
                bundle.writestr(f'kotoba-{pid}-{index+1:05}.mp3',clip.stdout)
        return Response(archive.getvalue(),media_type='application/zip',headers={'Content-Disposition':'attachment; filename="anki-with-audio.zip"'})
    raise HTTPException(404,'Unknown export format')

@app.get('/api/projects/{pid}/render')
def render_video(pid: str, preview: bool = False):
    with media_lock(pid + '-render'):
        return _render_video(pid, preview)

def _render_video(pid: str, preview: bool):
    project = project_or_404(pid)
    segments = get_project(pid)['segments']
    if not segments:
        raise HTTPException(422, 'Add at least one dialogue line before rendering')
    ass_text = make_ass(segments)
    revision = hashlib.sha256((ass_text + str(project['audio_stream']) + project['channel']).encode()).hexdigest()[:16]
    subtitle = ROOT / (pid + '-subtitles-' + revision + '.ass')
    output = ROOT / (pid + '-subtitled-' + revision + '.mp4')
    temporary = ROOT / (pid + '-subtitled-' + revision + '.partial.mp4')
    if output.exists():
        return FileResponse(output, media_type='video/mp4',
                            **({'headers': {'Content-Disposition': 'inline'}} if preview else {'filename': 'kotoba-lesson.mp4'}))
    subtitle.write_text(ass_text, encoding='utf-8-sig')
    # Video is burned through libass; encoder prefers the local NVIDIA GPU.
    # Use a relative name to avoid Windows drive letters and backslashes in the ASS filter.
    filter_arg = 'ass=' + subtitle.name
    for encoder in ('h264_nvenc', 'libx264'):
        cmd = ['ffmpeg','-y','-v','error','-i',project['video_path'],
               '-map','0:v:0','-map',f"0:{project['audio_stream']}",'-vf',filter_arg,'-c:v',encoder,'-c:a','aac']
        if project['channel'] != 'mix':
            cmd += ['-af', f"pan=mono|c0=c{'0' if project['channel']=='left' else '1'}"]
        cmd += ['-movflags','+faststart',str(temporary)]
        try:
            done = subprocess.run(cmd,capture_output=True,text=True,timeout=3600,cwd=ROOT)
        except subprocess.TimeoutExpired:
            temporary.unlink(missing_ok=True)
            raise HTTPException(504, 'Rendering timed out')
        if done.returncode == 0:
            project_or_404(pid)
            os.replace(temporary, output)
            if preview:
                return FileResponse(output,media_type='video/mp4',headers={'Content-Disposition':'inline'})
            return FileResponse(output,media_type='video/mp4',filename='kotoba-lesson.mp4')
    temporary.unlink(missing_ok=True)
    raise HTTPException(500, 'Rendering failed: ' + done.stderr[-400:])

# Resume media cleanup if Windows released a locked file after an application restart.
with database() as db:
    pending_deletions = [r['project_id'] for r in db.execute("SELECT project_id FROM deletion_jobs WHERE state IN ('pending','failed')")]
for pending_pid in pending_deletions:
    threading.Thread(target=_cleanup_project_files,args=(pending_pid,),daemon=True).start()
