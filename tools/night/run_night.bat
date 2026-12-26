@echo off
rem Night tests: start now, stop by 09:00. Ctrl+C stops; a new start continues.
cd /d "%~dp0..\.."
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
"venv\Scripts\python.exe" "tools\night\night_run.py" --now --end 09:00 %*
pause
