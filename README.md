# Kotoba Studio

**Turn a Japanese video into a bilingual, interactive lesson — locally on Windows.**

Kotoba Studio combines Japanese speech recognition with Furigana, word timing, Vietnamese translation, and karaoke playback. Learners can upload a video, choose its Japanese audio track, correct the transcript, replay a sentence, and export subtitles or Anki cards. The interface supports Vietnamese, English, Japanese, light/dark themes, and mobile layouts.

![Kotoba Studio home screen](docs/images/home.png)

<table>
<tr><td width="50%"><img src="docs/images/lesson.png" alt="Sample lesson with Ruby and transcript"/><br/><sub>Sample lesson — demonstration content, not an AI benchmark.</sub></td><td width="50%"><img src="docs/images/upload.png" alt="Video upload dialog"/><br/><sub>Upload a video and create a lesson.</sub></td></tr>
</table>

## What makes it interesting

- **Speech to study material:** FFmpeg audio selection → VAD → optional diarization → Ruby-ASR → Qwen forced alignment → Hy-MT3 Japanese–Vietnamese translation → editable lesson.
- **Furigana-aware karaoke:** Kanji and its reading share token timing. The player follows media time through seek, pause, speed changes, and sentence loops. Captions can be resized live from the player settings.
- **Useful exports:** ASS, subtitle-burned MP4, lesson JSON, Anki CSV, and an Anki ZIP with audio clips. MP4 rendering tries NVIDIA NVENC and falls back to libx264.
- **Local-first workflow:** FastAPI and SQLite store projects, jobs, segments, timing, and stage metrics. Interrupted processing can reuse supported checkpoints. Settings expose installed providers, download progress, and Hugging Face token entry for gated pyannote models.
- **Native Windows setup:** `uv` manages Python dependencies; the setup script provisions the default models, CUDA PyTorch, llama.cpp, and frontend dependencies. No WSL or Docker required.

## Try it on Windows 10/11

Install Python 3.12, [uv](https://docs.astral.sh/uv/), Node.js 20+, and FFmpeg (`ffmpeg` and `ffprobe` on `PATH`; libass required for burned captions). An NVIDIA GPU with a compatible driver is required by the default CUDA setup; the project targets an RTX 3060 12 GB.

```powershell
.\scripts\setup-windows.cmd
.\scripts\start-windows.cmd
```

Open **http://127.0.0.1:5173**. Initial setup downloads several GB of model weights and can be rerun after an interrupted download. Accept the [pyannote Community-1 terms](https://huggingface.co/pyannote/speaker-diarization-community-1) and enter an HF token in Settings if you choose that provider. Project files and SQLite live under `backend\data`; set `KOTOBA_DATA` to change the location.

1. Upload a Japanese video and select the correct audio track and channel (Left, Right, or Mix).
2. Choose subtitle style and providers, then select **Create subtitles with AI**. The job reports stages and progress.
3. Edit Japanese, Furigana, translation, or timing; use sentence loop and player subtitle settings to study.
4. Export ASS, MP4, JSON, or Anki material.

The bundled sample lesson lets you explore the UI without downloading a video. The screenshots above were captured from the running web app; the sample lesson is illustrative.

## Architecture

| Layer | Implementation |
| --- | --- |
| Web | React, TypeScript, Vite, Astryx components, Playwright |
| API and storage | FastAPI, Python 3.12, `uv`, SQLite |
| Audio and video | FFmpeg/ffprobe, libass, H.264 NVENC with x264 fallback |
| Japanese speech | FireRedVAD, Ruby-ASR-1.7B, Qwen3-ForcedAligner-0.6B |
| Optional speakers | Nemotron 3 or pyannote Community-1 |
| Translation | Hy-MT3-1.8B GGUF via llama.cpp, Transformers fallback |

The backend stores alignment status separately from the editable transcript. Failed or stale timing shows static captions instead of pretending to have accurate karaoke. Translation provider fallback avoids retrying a failed server for every sentence; completed intermediate work is checkpointed where supported. A stage profiler exposes processing time and RTF for investigation rather than asserting unmeasured speedups.

## Optional native subtitle pagination

The ASS subtitle pagination helper has an optional Rust/PyO3 implementation, verified with Rust Anything. Python remains the fallback; the standard Windows installation is unchanged. See [build, validation and rollback instructions](backend/rust/timing-rs/README.md).

## Verification

```powershell
.\backend\.venv\Scripts\python.exe -m pytest backend\tests -q
npm run build --prefix frontend
npm exec --prefix frontend -- playwright install chromium
npm run test --prefix frontend
```

GitHub Actions runs backend regressions, the frontend build, Playwright UI coverage, a Chrome DevTools MCP smoke check, and a Windows file-lock deletion test. See the workflow at `.github/workflows/dropdown-visual.yml`.

**Current limits:** This repository does not publish a measured Japanese speech accuracy benchmark or a verified RTX 3060 throughput number. A sample lesson screenshot is not evidence of ASR/translation accuracy. Long-video performance and model compatibility should be measured on the target Windows machine before production use. This is a local personal tool; multi-user authentication and a distributed job queue are outside its current scope.

## Repository map

- `backend/app/` — API, processing workers, alignment, provider management, exports.
- `frontend/src/` — learning UI and video player.
- `backend/tests/`, `frontend/tests/` — backend and browser regressions.
- `scripts/` — Windows setup/start and development helpers.
