@echo off
rem Rough screening of installed models that have no bench results yet. Ctrl+C stops after the current turn.
cd /d "%~dp0..\.."
if not exist "venv\Scripts\python.exe" (
  echo venv not found. Run setup.bat in the app folder first.
  pause
  exit /b 1
)
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
"venv\Scripts\python.exe" "tools\model_bench\screen_models.py" %*
pause
а есть а3в и а2б? 