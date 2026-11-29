@echo off
setlocal
cd /d "%~dp0.."
if not exist "backend\.venv\Scripts\python.exe" (
    echo Chua cai backend. Doc huong dan Windows trong README.md.
    pause
    exit /b 1
)
"backend\.venv\Scripts\python.exe" "scripts\serve_windows.py"
if errorlevel 1 pause
