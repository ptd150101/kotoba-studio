# Kotoba performance baseline

Generate deterministic media for upload, extraction and preview measurements:

```powershell
python benchmarks/generate_baseline.py --cases short conversation long
```

These clips contain a sine tone, **not Japanese speech**. Do not use their ASR, translation or alignment output as a quality or inference benchmark. Record real, permitted Japanese speech fixtures separately (short dialogue, long lecture, noise, multiple speakers) and keep the original media, audio selection, model revision and settings fixed between runs. The job metrics endpoint is `/api/projects/{project_id}/jobs/{job_id}/metrics`. Record cold and warm runs separately, along with GPU/CPU use from the Windows machine. Do not infer speedups from CI or synthetic audio.

For controlled comparisons use `KOTOBA_ASR_BATCH`, `KOTOBA_ALIGN_BATCH` (1–8, default 2) and `KOTOBA_TRANSLATION_CONCURRENCY` (1–4, default 2). Set all three to 1 for the sequential baseline. Batch inference automatically reduces the batch on CUDA OOM. Verify model-specific behavior on real Japanese speech; CI does not load weights.

On the target Windows RTX 3060, process the **same real Japanese clip twice** (cold and warm) with identical settings, then run `python benchmarks/collect_windows.py PROJECT_ID` while the API is running. Save both outputs, and record video length, speaker count, noise and model versions. The script reads GPU identity and stage metrics from the running app; it does not produce a benchmark without actual completed jobs.
