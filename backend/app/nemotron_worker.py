"""Run Nemotron with its own Transformers version in a short-lived subprocess."""
from __future__ import annotations

import json
import sys
from pathlib import Path


def main(audio_path: str, model_path: str) -> None:
    import torch
    from transformers import AutoModelForAudioFrameClassification, AutoProcessor
    from .worker_local import RATE, read_wav

    audio = read_wav(Path(audio_path))
    processor = AutoProcessor.from_pretrained(model_path, local_files_only=True)
    model = AutoModelForAudioFrameClassification.from_pretrained(
        model_path, device_map='auto', local_files_only=True,
    )
    processor.set_streaming_mode('low_latency')

    def chunks():
        yield processor(audio[:processor.num_samples_first_audio_chunk],
                        sampling_rate=RATE, is_streaming=True, is_first_audio_chunk=True)
        mel_frame = processor.num_mel_frames_per_step
        start = processor.audio_chunk_start(mel_frame)
        while start + processor.num_samples_per_audio_chunk <= len(audio):
            end = start + processor.num_samples_per_audio_chunk
            yield processor(audio[start:end], sampling_rate=RATE, is_streaming=True,
                            is_first_audio_chunk=False)
            mel_frame += processor.num_mel_frames_per_step
            start = processor.audio_chunk_start(mel_frame)
        yield processor(audio[start:], sampling_rate=RATE, is_streaming=True,
                        is_first_audio_chunk=False, is_last_audio_chunk=True)

    speaker_cache, logits = None, []
    with torch.inference_mode():
        for inputs in chunks():
            inputs = inputs.to(model.device, dtype=model.dtype)
            output = model(**inputs, speaker_cache=speaker_cache)
            logits.append(output.logits.cpu())
            speaker_cache = output.speaker_cache
    segments = processor.extract_speaker_dict(torch.cat(logits, dim=1))[0]
    print(json.dumps([[float(s['Start']), float(s['End']), str(s['Speaker'])]
                      for s in segments]))


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
