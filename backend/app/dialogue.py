"""Separate original dialogue while preserving the residual soundtrack."""
from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

RATE = 44100
MODEL = 'DBS-TIGER-DnR'


def stem_key(project) -> str:
    if not project['video_path']:
        return ''
    source = Path(project['video_path'])
    stat = source.stat()
    return hashlib.sha256(json.dumps([MODEL, str(source), stat.st_size, stat.st_mtime_ns,
                                      project['audio_stream'], project['channel']]).encode()).hexdigest()


def separate(project, folder: Path, model_dir: Path, progress, cancelled, predict=None):
    """Return AAC background and speech tracks; residual = original - predicted speech."""
    import numpy as np
    import soundfile as sf

    folder.mkdir(parents=True, exist_ok=True)
    key = stem_key(project)
    background, speech = (folder / f'{key}.{name}.m4a' for name in ('background', 'dialogue'))
    if background.is_file() and speech.is_file():
        return background, speech
    source = folder / f'{key}.source.wav'
    predicted = folder / f'{key}.speech.working.wav'
    residual = folder / f'{key}.background.working.wav'
    outputs = [background.with_suffix('.working.m4a'), speech.with_suffix('.working.m4a')]
    command = ['ffmpeg', '-y', '-v', 'error', '-i', project['video_path'],
               '-map', f"0:{project['audio_stream']}"]
    if project['channel'] != 'mix':
        command += ['-af', f"pan=mono|c0=c{'0' if project['channel']=='left' else '1'}"]
    command += ['-ac', '2', '-ar', str(RATE), '-c:a', 'pcm_f32le', '-rf64', 'auto', str(source)]
    try:
        subprocess.run(command, check=True, capture_output=True, timeout=3600)
        if cancelled():
            raise InterruptedError('Dialogue separation cancelled')
        if predict is None:
            import torch
            from dbs.models import DBSTIGER
            from dbs.engine import separate as infer
            model = DBSTIGER.from_pretrained(str(model_dir)).to('cuda' if torch.cuda.is_available() else 'cpu').eval()

            def predict(samples):
                mono = torch.from_numpy(samples.mean(axis=1)).to(next(model.parameters()).device)[None, None]
                with torch.inference_mode():
                    stems = infer(model, mono, {'mode':'chunked','chunk_seconds':6.0,'hop_seconds':3.0},
                                  sample_rate=RATE)[0]
                return stems[2].reshape(-1).float().cpu().numpy()

        with sf.SoundFile(source) as original, sf.SoundFile(predicted, 'w', samplerate=RATE,
                                                              channels=1, subtype='FLOAT') as writer:
            total = original.frames
            block, overlap = RATE * 30, RATE * 3
            starts = list(range(0, max(total - overlap, 1), block - overlap))
            tail = None
            for index, start in enumerate(starts):
                if cancelled():
                    raise InterruptedError('Dialogue separation cancelled')
                original.seek(start)
                audio = original.read(min(block, total - start), dtype='float32', always_2d=True)
                result = np.asarray(predict(audio), dtype='float32').reshape(-1)
                if len(result) != len(audio) or not np.isfinite(result).all():
                    raise ValueError('Dialogue separator returned invalid audio')
                if tail is not None:
                    width = min(len(tail), len(result))
                    fade = np.linspace(0, 1, width, dtype='float32')
                    result[:width] = tail[:width] * (1 - fade) + result[:width] * fade
                last = start + len(audio) >= total
                if last:
                    writer.write(result)
                else:
                    writer.write(result[:-overlap]); tail = result[-overlap:].copy()
                progress(index + 1, len(starts))
        with sf.SoundFile(source) as original, sf.SoundFile(predicted) as voice, \
             sf.SoundFile(residual, 'w', samplerate=RATE, channels=original.channels, subtype='FLOAT') as writer:
            while True:
                audio = original.read(RATE * 10, dtype='float32', always_2d=True)
                if not len(audio):
                    break
                separated = voice.read(len(audio), dtype='float32', always_2d=True)
                if len(separated) != len(audio):
                    raise ValueError('Dialogue stem duration differs from original audio')
                writer.write(audio - separated)
        for wav, target in zip((residual, predicted), outputs):
            if cancelled():
                raise InterruptedError('Dialogue separation cancelled')
            subprocess.run(['ffmpeg', '-y', '-v', 'error', '-i', str(wav), '-c:a', 'aac',
                            '-b:a', '192k', str(target)], check=True, capture_output=True, timeout=3600)
        for temporary, final in zip(outputs, (background, speech)):
            temporary.replace(final)
        return background, speech
    finally:
        for temporary in (source, predicted, residual, *outputs):
            temporary.unlink(missing_ok=True)
