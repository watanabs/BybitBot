@echo off
cd /d "%~dp0"
if exist .venv\Scripts\python.exe (
  .venv\Scripts\python.exe dashboard.py
) else (
  py -3 dashboard.py
)
pause
