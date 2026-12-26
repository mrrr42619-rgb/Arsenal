@echo off
title Арсенал - установка
cd /d "%~dp0"
echo.
echo ============================================================
echo    АРСЕНАЛ - УСТАНОВКА НА ЭТОТ КОМПЬЮТЕР
echo ============================================================
echo.

set "PY="
if exist "%~dp0python_path.txt" set /p PY=<"%~dp0python_path.txt"
if defined PY if not exist "%PY%" set "PY="
if not defined PY where py >nul 2>&1
if not defined PY if not errorlevel 1 set "PY=py -3"
if not defined PY where python >nul 2>&1
if not defined PY if not errorlevel 1 set "PY=python"

if not defined PY goto NOPYTHON

%PY% -c "import sys; sys.exit(0 if sys.version_info>=(3,9) else 1)" >nul 2>&1
if errorlevel 1 goto NOPYTHON

chcp 65001 >nul
%PY% "%~dp0setup_arsenal.py" %*
goto FINISH

:NOPYTHON
chcp 65001 >nul
echo.
echo  PYTHON 3.9 ИЛИ НОВЕЕ НЕ НАЙДЕН
echo  ------------------------------------------------------------
echo  Без него Арсенал не установится. Это разово:
echo    1) нажмите "Установить" на странице, которая сейчас откроется;
echo    2) ВАЖНО: на первом экране поставьте галочку
echo       "Add python.exe to PATH";
echo    3) дождитесь конца установки и запустите УСТАНОВИТЬ.bat снова.
echo.
start "" "https://www.python.org/downloads/windows/"

:FINISH
echo.
echo Нажмите любую клавишу, чтобы закрыть окно.
pause >nul
