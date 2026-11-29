@echo off
setlocal
cd /d "%~dp0.."
echo Installing default Python dependencies and CUDA PyTorch...
uv sync --project backend --extra test --inexact
if errorlevel 1 goto fail
echo Checking CUDA and downloading default models...
set "PYTHONPATH=%CD%\backend;%PYTHONPATH%"
"backend\.venv\Scripts\python.exe" -m app.bootstrap_models
if errorlevel 1 goto fail
echo Installing llama.cpp Windows CUDA server...
"backend\.venv\Scripts\python.exe" -m app.install_llama
if errorlevel 1 goto fail
echo Installing frontend dependencies...
call npm ci --prefix frontend
if errorlevel 1 goto fail
echo Setup complete. Run scripts\start-windows.cmd
exit /b 0
:fail
echo Setup failed. Check the message above and rerun this script.
exit /b 1
