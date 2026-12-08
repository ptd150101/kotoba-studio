@echo off
setlocal
set "KOTOBA_ROOT=%~dp0.."
set "PYTHONPATH=%KOTOBA_ROOT%\backend;%PYTHONPATH%"
"%KOTOBA_ROOT%\backend\.venv\Scripts\python.exe" -m app.worker_local %*
