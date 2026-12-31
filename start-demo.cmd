@echo off
chcp 65001 >nul
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" -X utf8 server.py --open
) else (
  python -X utf8 server.py --open
)
if errorlevel 1 pause
