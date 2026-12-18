@echo off
rem Scene-to-picture test bench window.
cd /d "%~dp0..\.."
if not exist "venv\Scripts\pythonw.exe" (
  echo venv not found. Run setup.bat in the app folder first.
  pause
  exit /b 1
)
set PYTHONIOENCODING=utf-8
start "" "venv\Scripts\pythonw.exe" "tools\sd_bench\sd_bench_ui.py"
