#!/usr/bin/env bash
set -euo pipefail
backend/.venv/bin/uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000 &
API_PID=$!
trap 'kill "$API_PID" 2>/dev/null || true' EXIT
npm --prefix frontend run dev -- "$@"
