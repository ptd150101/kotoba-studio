# Kotoba performance baseline

Generate deterministic media for upload, extraction and preview measurements:

```powershell
python benchmarks/generate_baseline.py --cases short conversation long
```

These clips contain a sine tone, **not Japanese speech**. Do not use their ASR, translation or alignment output as a quality or inference benchmark. Record real, permitted Japanese speech fixtures separately (short dialogue, long lecture, noise, multiple speakers) and keep the original media, audio selection, model revision and settings fixed between runs. The job metrics endpoint is `/api/projects/{project_id}/jobs/{job_id}/metrics`. Record cold and warm runs separately, along with GPU/CPU use from the Windows machine. Do not infer speedups from CI or synthetic audio.
