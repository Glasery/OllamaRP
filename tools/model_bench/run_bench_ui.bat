@echo off
rem Model bench window: pick a model, parameter sets, press Start.
cd /d "%~dp0..\.."
if not exist "venv\Scripts\pythonw.exe" (
  echo venv not found. Run setup.bat in the app folder first.
  pause
  exit /b 1
)
set PYTHONIOENCODING=utf-8
start "" "venv\Scripts\pythonw.exe" "tools\model_bench\bench_ui.py"
я