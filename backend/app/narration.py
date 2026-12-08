"""Generate one cached Vietnamese narration track on the video's timeline."""
from __future__ import annotations

import hashlib
import json
import math
import subprocess
import wave
import os
from functools import lru_cache
from pathlib import Path
from urllib.request import Request, urlopen

RATE = 48000
VOICE = 'Hải Đăng'


def fingerprint(project, rows, model_version: str) -> str:
    source = [model_version, VOICE, project['duration'], project['audio_stream'], project['channel'],
              [(r['id'], r['start'], r['end'], r.get('japanese', ''), r['vietnamese']) for r in rows]]
    return hashlib.sha256(json.dumps(source, ensure_ascii=False).encode()).hexdigest()


def clip_key(text: str, model_version: str) -> str:
    return hashlib.sha256(json.dumps([model_version, VOICE, text], ensure_ascii=False).encode()).hexdigest()


@lru_cache(maxsize=1)
def _engine():
    from vieneu import Vieneu
    # Explicit ONNX prevents a CUDA model competing with ASR on a 12 GB GPU.
    return Vieneu(backend='onnx')


def synthesize(text: str, destination: Path):
    engine = _engine()
    engine.save(engine.infer(text, voice=VOICE), str(destination))


def shorten_for_voice(japanese: str, vietnamese: str, seconds: float) -> str:
    """Rewrite only the spoken track; keep the lesson translation intact."""
    prompt = (f'Japanese: {japanese}\nVietnamese translation: {vietnamese}\n'
              f'Rewrite the Vietnamese as natural film narration that can be spoken within {seconds:.1f} seconds. '
              'Preserve the facts, names and meaning. Be concise. Return ONLY one Vietnamese sentence.')
    payload = {'model': os.environ.get('KOTOBA_TRANSLATION_MODEL', 'hy-mt3'),
               'messages': [{'role': 'user', 'content': prompt}], 'temperature': .2, 'max_tokens': 160}
    endpoint = os.environ.get('KOTOBA_TRANSLATION_URL', 'http://127.0.0.1:8081/v1/chat/completions')
    request = Request(endpoint, data=json.dumps(payload).encode(), headers={'Content-Type': 'application/json'})
    with urlopen(request, timeout=45) as response:
        return json.load(response)['choices'][0]['message']['content'].strip().strip('"')


def build_track(project, rows, folder: Path, model_version: str, progress, cancelled,
                synthesize_clip=synthesize, shorten=shorten_for_voice):
    """Write AAC atomically; invalid/long lines remain original-audio-only."""
    folder.mkdir(parents=True, exist_ok=True)
    ordered = sorted((r for r in rows if r['vietnamese'].strip()), key=lambda r: (r['start'], r['id']))
    if not ordered:
        raise ValueError('No Vietnamese translations to narrate')
    digest = fingerprint(project, rows, model_version)
    pcm = folder / (digest + '.working.wav')
    output = folder / (digest + '.working.m4a')
    clips = []
    warnings = []
    spoken_lines = {}
    try:
        for index, row in enumerate(ordered):
            if cancelled():
                raise InterruptedError('Narration cancelled')
            text = row['vietnamese'].strip()
            clip = folder / (clip_key(text, model_version) + '.wav')
            progress(index, len(ordered), 'loading' if index == 0 else 'generating')
            if not clip.is_file():
                temp = clip.with_suffix('.tmp.wav')
                try:
                    synthesize_clip(text, temp)
                    temp.replace(clip)
                finally:
                    temp.unlink(missing_ok=True)
            with wave.open(str(clip), 'rb') as reader:
                if reader.getnchannels() != 1 or reader.getsampwidth() != 2 or reader.getframerate() != RATE:
                    raise ValueError('VieNeu must output mono 48 kHz PCM16 WAV')
                length = reader.getnframes() / RATE
            next_start = ordered[index + 1]['start'] if index + 1 < len(ordered) else project['duration']
            available = max(0, min(next_start, project['duration']) - row['start'])
            if not math.isfinite(available) or available <= 0:
                warnings.append(row['id']); continue
            if length > available * 1.25:
                # Reuse the same rewrite across retries; never silently alter stored subtitles.
                rewrite_path = folder / (clip_key(text + f'/{available:.3f}', model_version) + '.spoken.json')
                for attempt in range(2):
                    if cancelled():
                        raise InterruptedError('Narration cancelled')
                    progress(index, len(ordered), 'shortening')
                    try:
                        if attempt == 0 and rewrite_path.is_file():
                            shorter = json.loads(rewrite_path.read_text(encoding='utf-8'))
                        else:
                            shorter = shorten(row.get('japanese', ''), text, available)
                    except Exception:
                        break
                    if not shorter or len(shorter) >= len(text) or shorter == row['vietnamese'].strip():
                        break
                    text = shorter
                    clip = folder / (clip_key(text, model_version) + '.wav')
                    if not clip.is_file():
                        temp = clip.with_suffix('.tmp.wav')
                        try:
                            synthesize_clip(text, temp)
                            temp.replace(clip)
                        finally:
                            temp.unlink(missing_ok=True)
                    with wave.open(str(clip), 'rb') as reader:
                        if (reader.getnchannels(), reader.getsampwidth(), reader.getframerate()) != (1, 2, RATE):
                            raise ValueError('VieNeu must output mono 48 kHz PCM16 WAV')
                        length = reader.getnframes() / RATE
                    if attempt == 0:
                        rewrite_path.write_text(json.dumps(text, ensure_ascii=False), encoding='utf-8')
                    if length <= available * 1.25:
                        spoken_lines[row['id']] = text
                        break
            if length > available:
                if length / available > 1.25:
                    warnings.append(row['id']); continue
                fitted = folder / (clip_key(text, model_version) + f'-{round(available * 1000)}.wav')
                if not fitted.is_file():
                    temporary = fitted.with_suffix('.tmp.wav')
                    try:
                        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', str(clip), '-af',
                                        f'atempo={min(1.25, length / available * 1.01):.6f}', '-ar', str(RATE), '-ac', '1', str(temporary)],
                                       check=True, timeout=90, capture_output=True)
                        temporary.replace(fitted)
                    finally:
                        temporary.unlink(missing_ok=True)
                clip = fitted
            clips.append((row['start'], clip, row['id'], available))
            progress(index + 1, len(ordered), 'generating')
        if cancelled():
            raise InterruptedError('Narration cancelled')
        if not clips:
            raise ValueError('All translated lines are too long for their time slots')
        intervals = []
        with wave.open(str(pcm), 'wb') as track:
            track.setnchannels(1); track.setsampwidth(2); track.setframerate(RATE)
            written = 0
            for start, clip, sid, available in clips:
                offset = round(start * RATE)
                while written < offset:
                    count = min(offset - written, RATE)
                    track.writeframes(b'\0\0' * count); written += count
                with wave.open(str(clip), 'rb') as reader:
                    payload = reader.readframes(reader.getnframes())
                max_frames = round(available * RATE)
                if len(payload) // 2 > max_frames:
                    # An atempo rounding edge must not truncate the utterance.
                    warnings.append(sid); continue
                track.writeframes(payload); written += len(payload) // 2
                intervals.append([start, written / RATE])
            total = round(project['duration'] * RATE)
            while written < total:
                count = min(total - written, RATE)
                track.writeframes(b'\0\0' * count); written += count
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', str(pcm), '-c:a', 'aac', '-b:a', '128k', str(output)],
                       check=True, timeout=max(120, project['duration'] * 2), capture_output=True)
        if cancelled():
            raise InterruptedError('Narration cancelled')
        return output, {'fingerprint': digest, 'intervals': intervals, 'warnings': warnings,
                        'spoken_lines': spoken_lines,
                        'completed': len(intervals), 'total': len(ordered)}
    finally:
        pcm.unlink(missing_ok=True)
