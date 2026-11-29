@echo off
setlocal
cd /d "%~dp0.."
where uv >nul 2>&1
if errorlevel 1 (
    echo uv not found. Install uv and run scripts\setup-windows.cmd.
    pause
    exit /b 1
)
echo Checking Python dependencies...
uv sync --project backend --inexact --frozen
if errorlevel 1 (
    echo Python dependencies could not be updated. Check the message above.
    pause
    exit /b 1
)
if not exist "backend\.venv\Scripts\python.exe" (
    echo Chua cai backend. Doc huong dan Windows trong README.md.
    pause
    exit /b 1
)
"backend\.venv\Scripts\python.exe" "scripts\serve_windows.py"
if errorlevel 1 pause
