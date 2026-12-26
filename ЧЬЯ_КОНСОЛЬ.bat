@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist "%~dp0ЧЬЯ_КОНСОЛЬ.py" goto NOFILE
set "PY=python"
if exist "%~dp0.venv\Scripts\python.exe" set "PY=%~dp0.venv\Scripts\python.exe"
if exist "%~dp0venv\Scripts\python.exe" set "PY=%~dp0venv\Scripts\python.exe"
"%PY%" "%~dp0ЧЬЯ_КОНСОЛЬ.py" %*
echo.
pause
exit /b 0

:NOFILE
echo.
echo   Рядом с этим файлом нет ЧЬЯ_КОНСОЛЬ.py.
echo   Положите оба файла в папку программы и запустите снова.
echo.
pause
exit /b 1
