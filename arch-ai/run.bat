@echo off
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" -m arch_ai
  exit /b %errorlevel%
)
where py >nul 2>&1 && (
  py -m arch_ai
  exit /b %errorlevel%
)
python -m arch_ai
