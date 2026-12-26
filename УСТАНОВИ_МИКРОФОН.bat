@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PY=
if exist "python_path.txt" (
  set /p PY=<python_path.txt
)
if not exist "%PY%" if exist ".venv\Scripts\python.exe" set PY=.venv\Scripts\python.exe
if not exist "%PY%" set PY=python
"%PY%" "“‘’€Ž‚ˆ_ŒˆŠŽ”Ž.py"
if errorlevel 1 (
  echo.
  echo …á«¨ ¢ëè¥ ®è¨¡ª  - § ¯ãáâ¨â¥ ¢àãç­ãî:
  echo    python “‘’€Ž‚ˆ_ŒˆŠŽ”Ž.py
  pause
)
