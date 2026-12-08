"""Optional local inference worker. Install model dependencies and weights separately.

Reads one request on stdin, writes one JSON object on stdout. Diagnostics go to stderr.
"""
from __future__ import annotations
import gc
import json
import os
import re
import subprocess
import sys
import tempfile
import wave
import time
import hashlib
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from urllib.request import Request, urlopen
from .hf_credentials import get_token

RATE = 16000
MODEL_ROOT = Path(os.environ.get('KOTOBA_DATA', Path(__file__).resolve().parents[1] / 'data')) / 'models'

def report(stage, progress, completed=0, total=0, detail=''):
    print('KOTOBA_PROGRESS '+json.dumps({'stage':stage,'progress':progress,'completed':completed,
                                          'total':total,'detail':detail},ensure_ascii=False),
          file=sys.stderr,flush=True)

@contextmanager
def measured(stage, **metadata):
    started=time.perf_counter()
    try:
        yield
    finally:
        event={'stage':stage,'duration_ms':round((time.perf_counter()-started)*1000,2),**metadata}
        print('KOTOBA_METRIC '+json.dumps(event),file=sys.stderr,flush=True)

def metric_since(stage, started, **metadata):
    print('KOTOBA_METRIC '+json.dumps({'stage':stage,'duration_ms':round((time.perf_counter()-started)*1000,2),**metadata}),file=sys.stderr,flush=True)

def read_wav(path, start=None, end=None):
    import numpy as np
    with wave.open(str(path),'rb') as wav:
        if (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) != (RATE, 1, 2):
            raise ValueError('Expected 16 kHz 16-bit mono WAV')
        first=max(0,round(start*RATE)) if start is not None else 0
        last=min(wav.getnframes(),round(end*RATE)) if end is not None else wav.getnframes()
        wav.setpos(min(first,wav.getnframes()))
        audio=np.frombuffer(wav.readframes(max(0,last-first)),dtype='<i2').astype('float32')/32768
    return audio

def write_wav(path, samples):
    import numpy as np
    with wave.open(str(path),'wb') as wav:
        wav.setnchannels(1);wav.setsampwidth(2);wav.setframerate(RATE)
        wav.writeframes((np.clip(samples,-1,1)*32767).astype('<i2').tobytes())

def vad_intervals(path, mode, duration):
    if mode == 'firered':
        from fireredvad import FireRedVad, FireRedVadConfig
        model_dir=os.environ.get('FIRERED_MODEL_DIR') or str(MODEL_ROOT / 'firered' / 'VAD')
        if not model_dir:
            raise RuntimeError('Set FIRERED_MODEL_DIR to the downloaded FireRedVAD/VAD folder')
        config=FireRedVadConfig(use_gpu=False,smooth_window_size=5,speech_threshold=.4,
          min_speech_frame=20,max_speech_frame=2000,min_silence_frame=20,merge_silence_frame=0,
          extend_speech_frame=0,chunk_max_frame=30000)
        vad=FireRedVad.from_pretrained(model_dir,config)
        result,_=vad.detect(str(path))
        raw=result['timestamps']
    elif mode == 'silero':
        import torch
        from silero_vad import load_silero_vad, get_speech_timestamps
        audio=read_wav(path)
        model=load_silero_vad()
        raw=[(v['start']/RATE,v['end']/RATE) for v in get_speech_timestamps(torch.from_numpy(audio),model,sampling_rate=RATE)]
    elif mode == 'webrtc':
        import webrtcvad
        detector=webrtcvad.Vad(2)
        frame_samples=RATE*30//1000
        with wave.open(str(path),'rb') as wav:
            pcm=wav.readframes(wav.getnframes())
        raw=[];begin=None;last_end=0
        for offset in range(0,len(pcm)-frame_samples*2+1,frame_samples*2):
            end=(offset//2+frame_samples)/RATE
            speech=detector.is_speech(pcm[offset:offset+frame_samples*2],RATE)
            if speech and begin is None:begin=offset/2/RATE
            if not speech and begin is not None:
                raw.append((begin,end));begin=None
            last_end=end
        if begin is not None:raw.append((begin,last_end))
    else:
        raise RuntimeError(f'VAD backend {mode} is not installed; select FireRed or Silero')
    # Padding, then join brief silences. Split long runs with overlap.
    padded=[]
    for start,end in raw:
        start=max(0,float(start)-.25);end=min(duration,float(end)+.25)
        if padded and start-padded[-1][1] <= .35:
            padded[-1]=(padded[-1][0],max(end,padded[-1][1]))
        else:
            padded.append((start,end))
    chunks=[]
    for start,end in padded:
        while end-start>15:
            chunks.append((start,start+15))
            start+=14.4
        if end-start>.12:chunks.append((start,end))
    return chunks

def diarize(path, mode, audio):
    if mode == 'disabled':return [],False
    import torch
    turns=[]
    if mode in ('nemotron','auto'):
        try:
            from .providers import nemotron_runtime, nemotron_runtime_ready
            runtime=nemotron_runtime(MODEL_ROOT.parent)
            model_id=MODEL_ROOT / 'nemotron'
            if not nemotron_runtime_ready(MODEL_ROOT.parent) or not (model_id / 'model.safetensors').is_file():
                raise RuntimeError('Nemotron runtime or model not installed. Install it from Settings.')
            env=os.environ.copy()
            env['PYTHONPATH']=os.pathsep.join([str(runtime),str(Path(__file__).resolve().parents[1]),env.get('PYTHONPATH','')])
            result=subprocess.run([sys.executable,'-m','app.nemotron_worker',str(path),str(model_id)],
                                  capture_output=True,text=True,encoding='utf-8',errors='replace',
                                  env=env,timeout=3600)
            if result.returncode:
                raise RuntimeError('Nemotron inference failed: '+result.stderr[-600:])
            turns=[(float(a),float(b),str(who)) for a,b,who in json.loads(result.stdout)]
            count=len({t[2] for t in turns})
            if count<8 or mode=='nemotron':return turns,count>=8
        except (ImportError, OSError, ValueError, AttributeError, RuntimeError,
                subprocess.TimeoutExpired, json.JSONDecodeError) as exc:
            if mode=='nemotron':
                raise RuntimeError('Nemotron failed: '+str(exc)[-600:]) from exc
            # Auto can still use pyannote if authorized, otherwise mark the
            # transcript rather than aborting the entire video.
            if not get_token():return [],True
    if mode in ('pyannote','auto'):
        try:
            from pyannote.audio import Pipeline
            token=get_token()
            if not token:
                if mode=='auto':return turns,True
                raise RuntimeError('Accept the pyannote model terms and set HF_TOKEN')
            model_id=str(MODEL_ROOT / 'pyannote') if (MODEL_ROOT / 'pyannote').exists() else 'pyannote/speaker-diarization-community-1'
            pipeline=Pipeline.from_pretrained(model_id,token=token)
            if torch.cuda.is_available():
                pipeline.to(torch.device('cuda'))
            output=pipeline(str(path))
            turns=[(float(t.start),float(t.end),str(spk)) for t,spk in output.speaker_diarization]
            del pipeline;gc.collect()
            if torch.cuda.is_available():torch.cuda.empty_cache()
            return turns,False
        except Exception as exc:
            if mode!='auto':raise
            print(f'Pyannote unavailable; continuing without speaker labels: {exc}',file=sys.stderr)
            return turns,True
    return [],False

def speaker_for(turns,start,end):
    overlap={}
    for a,b,who in turns:
        weight=max(0,min(end,b)-max(start,a))
        overlap[who]=overlap.get(who,0)+weight
    return max(overlap,key=overlap.get) if overlap and max(overlap.values())>.05 else ''

def clean_ruby(text):
    return re.sub(r'([々〆〇ヶ一-龯]+)\[([^\[\]]+)\]',r'\1',text)

def split_subtitle(text, start, end, max_chars=21):
    """Build short cues at punctuation or phrase boundaries, keeping Ruby intact."""
    atoms = re.findall(r'[々〆〇ヶ一-龯]+\[[^\[\]]+\]|.', text, re.S)
    def length(part):
        return len(clean_ruby(part))
    chunks = []
    cursor = 0
    while cursor < len(atoms):
        remaining = ''.join(atoms[cursor:])
        if length(remaining) <= max_chars:
            sentence_end = next((i+1 for i in range(cursor, len(atoms)-1)
                if clean_ruby(atoms[i]) in '。！？!?' or
                (clean_ruby(atoms[i]) in '、，,' and length(''.join(atoms[cursor:i+1])) >= 8
                 and length(''.join(atoms[i+1:])) >= 5)), None)
            if sentence_end:
                chunks.append(''.join(atoms[cursor:sentence_end]))
                cursor = sentence_end
                continue
            chunks.append(remaining)
            break
        count = 0
        candidates = []
        for index in range(cursor, len(atoms)):
            count += length(atoms[index])
            if count > max_chars:
                break
            if clean_ruby(atoms[index]) in '。！？!?' and index<len(atoms)-1:
                candidates=[(100,index+1)]
                break
            tail = length(''.join(atoms[index+1:]))
            if 0 < tail < 7:
                continue
            sentence_tail = next((length(''.join(atoms[index+1:j+1])) for j in range(index+1,len(atoms))
                                  if clean_ruby(atoms[j]) in '。！？!?'), tail)
            if 0 < sentence_tail < 7:
                continue
            ending = clean_ruby(atoms[index])
            bonus = 18 if ending in '。！？!?' else 7 if ending in '、，,' else 2 if ending in 'はがをにでとへもねよ' else 0
            if count >= 6:
                candidates.append((bonus - abs(count-max_chars)*.35, index+1))
        stop = max(candidates)[1] if candidates else min(cursor+1,len(atoms))
        chunks.append(''.join(atoms[cursor:stop]))
        cursor = stop
    if len(chunks) < 2:
        return [(text, start, end)]
    lengths = [max(1,length(c)) for c in chunks]
    total = sum(lengths)
    result = []
    used = 0
    for index, chunk in enumerate(chunks):
        a = start + (end-start)*used/total
        used += lengths[index]
        b = end if index == len(chunks)-1 else start + (end-start)*used/total
        result.append((chunk, round(a,3), round(b,3)))
    return result

def translate(text, context):
    url=os.environ.get('KOTOBA_TRANSLATION_URL','http://127.0.0.1:8081/v1/chat/completions')
    prompt='Translate the following Japanese text into Vietnamese. Only output the translated result, without explanation.\n'
    if context:prompt+=f'Previous sentence for context: {context}\n'
    prompt+=f'Text to translate: {text}'
    payload={'model':os.environ.get('KOTOBA_TRANSLATION_MODEL','hy-mt3'),
             'messages':[{'role':'user','content':prompt}], 'temperature':.3,'max_tokens':300}
    request=Request(url,data=json.dumps(payload).encode(),headers={'Content-Type':'application/json'})
    with urlopen(request,timeout=180) as response:
        return json.load(response)['choices'][0]['message']['content'].strip()

def local_translator():
    import torch
    from transformers import AutoTokenizer, AutoModelForCausalLM
    directory=MODEL_ROOT / 'hy-transformers'
    if not directory.exists():
        raise RuntimeError('Hy-MT3 Transformers model missing; rerun scripts/setup-windows.cmd')
    tokenizer=AutoTokenizer.from_pretrained(str(directory),trust_remote_code=True)
    model=AutoModelForCausalLM.from_pretrained(str(directory),dtype=torch.float16,device_map='cuda:0',trust_remote_code=True)
    model.eval()
    def infer(text,context):
        prompt='Translate the following Japanese text into Vietnamese. Only output the translated result without explanation:\n'+text
        if context:prompt='Previous sentence for context: '+context+'\n'+prompt
        inputs=tokenizer.apply_chat_template([{'role':'user','content':prompt}],add_generation_prompt=True,return_tensors='pt',return_dict=True).to(model.device)
        inputs.pop('token_type_ids', None)
        with torch.inference_mode():
            output=model.generate(**inputs,max_new_tokens=300,do_sample=False)
        return tokenizer.decode(output[0][inputs['input_ids'].shape[-1]:],skip_special_tokens=True).strip()
    return infer

def translate_segments(segments, server=translate, fallback_factory=local_translator, concurrency=1, checkpoint=None):
    fallback=None
    server_available=True
    texts=[clean_ruby(s['japanese']) for s in segments]
    started=time.perf_counter()
    last_save=started
    report('translation',83,total=len(segments),detail='hy-server')
    try:
        with ThreadPoolExecutor(max_workers=concurrency) as pool:
            for offset in range(0,len(segments),concurrency):
                indices=[i for i in range(offset,min(len(segments),offset+concurrency)) if not segments[i].get('vietnamese')]
                inputs=[(texts[i],texts[i-1] if i else '') for i in indices]
                futures=[pool.submit(server,*pair) for pair in inputs] if server_available else []
                # Drain the complete wave before allocating a fallback model.
                errors=set()
                for j,future in enumerate(futures):
                    try:
                        translated=future.result()
                        if not translated or not translated.strip():
                            raise ValueError('Translation provider returned empty text')
                        segments[indices[j]]['vietnamese']=translated
                    except Exception as exc:
                        errors.add(j)
                        server_available=False
                        print(f'Hy-MT3 server unavailable: {exc}',file=sys.stderr)
                for j,(i,pair) in enumerate(zip(indices,inputs)):
                    if futures and j not in errors:
                        continue
                    try:
                        if fallback is None:
                            report('translation',83,detail='local-fallback',completed=i,total=len(segments))
                            fallback=fallback_factory()
                        translated=fallback(*pair)
                        if not translated or not translated.strip():
                            raise ValueError('Fallback returned empty text')
                        segments[i]['vietnamese']=translated
                    except Exception as exc:
                        if fallback is None:
                            raise RuntimeError('Translation stopped because neither provider is available') from exc
                        print(f'Translation failed on line {i}: {exc}',file=sys.stderr)
                if checkpoint and time.perf_counter()-last_save>=5:
                    checkpoint(segments)
                    last_save=time.perf_counter()
                done=min(offset+concurrency,len(segments))
                report('translation',83+round(6*done/max(1,len(segments))),done,len(segments),detail='local-fallback' if fallback else 'hy-server')
    finally:
        if checkpoint:
            checkpoint(segments)
    metric_since('translation',started,segment_count=len(segments),provider='local-fallback' if fallback else 'hy-server',concurrency=concurrency)


def checkpoint_key(path, settings):
    digest=hashlib.sha256()
    stat=path.stat()
    digest.update(json.dumps([str(path),stat.st_size,stat.st_mtime_ns,settings,
                             os.environ.get('KOTOBA_TRANSLATION_URL'),os.environ.get('KOTOBA_TRANSLATION_MODEL')],
                            sort_keys=True).encode())
    for source in (Path(__file__),Path(__file__).with_name('timing.py')):
        digest.update(source.read_bytes())
    for model in sorted(MODEL_ROOT.rglob('*')):
        if model.is_file():
            stat=model.stat()
            digest.update(str((str(model.relative_to(MODEL_ROOT)),stat.st_size,stat.st_mtime_ns)).encode())
    return digest.hexdigest()


def write_checkpoint(path, key, segments):
    temporary=path.with_suffix('.partial.json')
    try:
        temporary.write_text(json.dumps({'key':key,'segments':segments},ensure_ascii=False,allow_nan=False),encoding='utf-8')
        os.replace(temporary,path)
    finally:
        temporary.unlink(missing_ok=True)


def inference_batches(items, infer, batch_size, *, on_error=None):
    """Keep output order; reduce the batch after OOM, isolate alignment failures."""
    import torch
    index = 0
    size = max(1,batch_size)
    while index < len(items):
        batch = items[index:index+size]
        oom = False
        try:
            results = infer(batch)
            if len(results) != len(batch):
                raise ValueError('Inference result count differs from input count')
        except torch.cuda.OutOfMemoryError:
            if len(batch) == 1:
                raise
            oom = True
        except Exception as exc:
            if len(batch) > 1 and on_error:
                size = 1
                continue
            if on_error is None:
                raise
            results = [on_error(batch[0],exc)]
        if oom:
            gc.collect()
            torch.cuda.empty_cache()
            size = max(1,len(batch)//2)
            continue
        yield from zip(batch,results)
        index += len(batch)


def batch_size(name, default=2):
    return max(1,min(8,int(os.environ.get(name,str(default)))))


def run(request):
    started=time.perf_counter()
    report('startup',20,detail='torch')
    import torch
    report('startup',20,detail='asr-libraries')
    from huggingface_hub import snapshot_download
    from qwen_asr import Qwen3ForcedAligner
    metric_since('imports',started)
    report('startup',20,detail='audio')
    path=Path(request['audio']); settings=request['settings']
    with measured('audio_decode'):
        audio=read_wav(path,request.get('start') if request.get('action')=='align' else None,
                       request.get('end') if request.get('action')=='align' else None)
    if request.get('action') == 'align':
        text=clean_ruby(request['japanese'])
        start=float(request['start']);end=float(request['end'])
        with tempfile.TemporaryDirectory() as temporary:
            chunk=(audio,RATE)
            model_id=str(MODEL_ROOT / 'qwen-aligner') if (MODEL_ROOT / 'qwen-aligner').exists() else 'Qwen/Qwen3-ForcedAligner-0.6B'
            aligner=Qwen3ForcedAligner.from_pretrained(model_id,dtype=torch.float16,device_map='cuda:0')
            aligned=aligner.align(audio=chunk,text=text,language='Japanese')[0]
            from .timing import map_tokens
            words=[{'text':word.text,'start_time':word.start_time,'end_time':word.end_time} for word in aligned]
            return {'timing':map_tokens(request['japanese'],words,start,end)}
    checkpoint=path.with_suffix('.checkpoint.json')
    key=checkpoint_key(path,settings)
    def save_checkpoint(segments):
        write_checkpoint(checkpoint,key,segments)
    def finish(segments):
        if settings.get('translation','local')!='none':
            save_checkpoint(segments)
            translate_segments(segments,concurrency=max(1,min(4,int(os.environ.get('KOTOBA_TRANSLATION_CONCURRENCY','2')))),checkpoint=save_checkpoint)
        if settings.get('translation','local')!='none' and any(not s.get('vietnamese') for s in segments):
            raise RuntimeError('Translation incomplete; retry to resume from checkpoint')
        return {'segments':segments}
    if checkpoint.exists():
        try:
            saved=json.loads(checkpoint.read_text(encoding='utf-8'))
        except (OSError,ValueError):
            saved={}
        if isinstance(saved,dict) and saved.get('key')==key and isinstance(saved.get('segments'),list):
            report('translation',83,total=len(saved['segments']),detail='checkpoint-resume')
            return finish(saved['segments'])
    else:
        saved={}
    if saved.get('key') != key:
        saved={}
    duration=len(audio)/RATE
    report('vad',21,detail=settings.get('vad','firered'))
    started=time.perf_counter()
    windows=vad_intervals(path,settings.get('vad','firered'),duration)
    metric_since('vad',started,chunk_count=len(windows))
    report('vad',28,total=len(windows))
    if not windows:return {'segments':[]}
    report('diarization',30,detail=settings.get('diarization','auto'))
    started=time.perf_counter()
    turns,_=diarize(path,settings.get('diarization','auto'),audio)
    metric_since('diarization',started,provider=settings.get('diarization','auto'))
    report('diarization',38,detail=f'{len(set(t[2] for t in turns))} speakers')
    distinct={t[2] for t in turns}
    # In the automatic mode, single-speaker videos do not show a redundant label.
    show_speaker=len(distinct)>1
    mode=settings.get('mode','subtitle')
    from .timing import map_tokens, split_aligned, deduplicate_overlap, timing_quality, trim_duplicate_prefix
    candidates=[tuple(c) for c in saved.get('candidates',[])]
    asr_batch=batch_size('KOTOBA_ASR_BATCH')
    align_batch=batch_size('KOTOBA_ALIGN_BATCH')
    indexed=list(enumerate(windows))
    def wave_for(start,end):
        return (audio[round(start*RATE):round(end*RATE)],RATE)
    asr_done=min(len(indexed),int(saved.get('asr_done',0))) if saved.get('phase') in ('asr','alignment') else 0
    if asr_done < len(indexed):
        from qwen_asr import Qwen3ASRModel
        report('ruby-model',40,detail='Loading Ruby-ASR model')
        repo=str(MODEL_ROOT / 'ruby') if (MODEL_ROOT / 'ruby' / mode).exists() else snapshot_download('hshispeech/Ruby-ASR-1.7B',allow_patterns=[f'{mode}/*'])
        started=time.perf_counter()
        model=Qwen3ASRModel.from_pretrained(f'{repo}/{mode}',dtype=torch.float16,device_map='cuda')
        metric_since('asr_load',started)
        report('asr',42,total=len(windows))
        asr_started=time.perf_counter()
        last_asr_save=asr_started
        def transcribe_batch(batch):
            return model.transcribe(audio=[wave_for(*window) for _,window in batch])
        for done,((i,(start,end)),result) in enumerate(inference_batches(indexed[asr_done:],transcribe_batch,asr_batch),asr_done+1):
            japanese=result.text.strip()
            if japanese:
                candidates.append((start,end,japanese,i))
            if time.perf_counter()-last_asr_save>=5 or done==len(windows):
                write_checkpoint(checkpoint,key,{'phase':'asr','asr_done':done,'candidates':candidates})
                last_asr_save=time.perf_counter()
            report('asr',42+round(27*done/len(windows)),done,len(windows))
        del model;gc.collect()
        metric_since('asr',asr_started,chunk_count=len(windows),segment_count=len(candidates),requested_batch_size=asr_batch)
        if torch.cuda.is_available():torch.cuda.empty_cache()
    write_checkpoint(checkpoint,key,{'phase':'alignment','asr_done':len(indexed),'candidates':candidates,
                                      'alignment_done':saved.get('alignment_done',0),
                                      'aligned_segments':saved.get('aligned_segments',[]),
                                      'previous_timing':saved.get('previous_timing',[]),
                                      'previous_end':saved.get('previous_end',-1)})
    report('aligner-model',70,detail='Loading forced aligner')
    aligner_id=str(MODEL_ROOT / 'qwen-aligner') if (MODEL_ROOT / 'qwen-aligner').exists() else 'Qwen/Qwen3-ForcedAligner-0.6B'
    started=time.perf_counter()
    aligner=Qwen3ForcedAligner.from_pretrained(aligner_id,dtype=torch.float16,device_map='cuda:0')
    metric_since('alignment_load',started)
    report('alignment',72,total=len(candidates))
    alignment_started=time.perf_counter()
    last_alignment_save=alignment_started
    alignment_done=min(len(candidates),int(saved.get('alignment_done',0))) if saved.get('phase')=='alignment' else 0
    segments=saved.get('aligned_segments',[]) if alignment_done else []
    previous_timing=saved.get('previous_timing',[]) if alignment_done else []
    previous_end=saved.get('previous_end',-1) if alignment_done else -1
    def align_batch_fn(batch):
        return aligner.align(audio=[wave_for(a,b) for a,b,_,_ in batch],
                             text=[clean_ruby(jp) for _,_,jp,_ in batch],
                             language=['Japanese']*len(batch))
    def align_error(candidate,exc):
        print(f'Align failed on chunk {candidate[3]}: {exc}',file=sys.stderr)
        return None
    for done,((start,end,japanese,window_index),aligned) in enumerate(
            inference_batches(candidates[alignment_done:],align_batch_fn,align_batch,on_error=align_error),alignment_done+1):
        try:
            if aligned is None:
                raise ValueError('No alignment returned')
            words=[{'text':w.text,'start_time':w.start_time,'end_time':w.end_time} for w in aligned]
            timing=map_tokens(japanese,words,start,end)
            original_timing=timing
            same_speaker = not show_speaker
            if show_speaker and previous_timing and timing:
                earlier = speaker_for(turns,previous_timing[-1]['start'],previous_timing[-1]['end'])
                later = speaker_for(turns,timing[0]['start'],timing[0]['end'])
                same_speaker = bool(earlier and earlier == later)
            if start < previous_end and same_speaker:
                japanese,timing=trim_duplicate_prefix(previous_timing,japanese,timing)
            previous_timing,previous_end=original_timing,end
            parts=split_aligned(japanese,start,end,timing) if japanese else []
        except Exception as exc:
            print(f'Align failed on chunk {window_index}: {exc}',file=sys.stderr)
            parts=[{'start':start,'end':end,'japanese':japanese,'timing':[]}]
        for part in parts:
            part['vietnamese']=''
            part['speaker']=speaker_for(turns,part['start'],part['end']) if show_speaker else ''
            part['alignment_status']=timing_quality(part['japanese'],part['start'],part['end'],part['timing'])
            if part['alignment_status']=='failed':
                part['timing']=[]
            segments.append(part)
        if time.perf_counter()-last_alignment_save>=5 or done==len(candidates):
            write_checkpoint(checkpoint,key,{'phase':'alignment','asr_done':len(indexed),'candidates':candidates,
                                              'alignment_done':done,'aligned_segments':segments,
                                              'previous_timing':previous_timing,'previous_end':previous_end})
            last_alignment_save=time.perf_counter()
        report('alignment',72+round(10*done/max(1,len(candidates))),done,len(candidates))
    del aligner;gc.collect()
    metric_since('alignment',alignment_started,segment_count=len(segments),requested_batch_size=align_batch)
    if torch.cuda.is_available():torch.cuda.empty_cache()
    segments=deduplicate_overlap(segments)
    return finish(segments)

if __name__=='__main__':
    if '--persistent' in sys.argv:
        # Warm Python/CUDA libraries once; model weights are evicted between GPU stages.
        import torch
        from huggingface_hub import snapshot_download
        from qwen_asr import Qwen3ForcedAligner
        print('KOTOBA_READY',file=sys.stderr,flush=True)
        for line in sys.stdin:
            try:
                result={'ok':True,'result':run(json.loads(line))}
            except Exception as exc:
                print(f'Worker failed: {exc}',file=sys.stderr,flush=True)
                result={'ok':False,'error':str(exc)[-600:]}
            print(json.dumps(result,ensure_ascii=False),flush=True)
    else:
        try:print(json.dumps(run(json.load(sys.stdin)),ensure_ascii=False))
        except Exception as exc:
            print(f'Worker failed: {exc}',file=sys.stderr)
            sys.exit(1)
