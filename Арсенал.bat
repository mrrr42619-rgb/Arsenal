@echo off
chcp 866 >nul
title Арсенал
cd /d "%~dp0"

rem ============================================================
rem   Арсенал - запуск без PyCharm.
rem   Сначала берём тот Python, которым ставились библиотеки
rem   (его записал установщик), и только потом ищем сами.
rem ============================================================

if not exist "%~dp0main.py" goto NOTUNPACKED

set "PY="
if exist "%~dp0pythonw_path.txt" set /p PY=<"%~dp0pythonw_path.txt"
if defined PY if not exist "%PY%" set "PY="

if not defined PY if exist "%~dp0.venv\Scripts\pythonw.exe" set "PY=%~dp0.venv\Scripts\pythonw.exe"
if not defined PY if exist "%~dp0venv\Scripts\pythonw.exe" set "PY=%~dp0venv\Scripts\pythonw.exe"

if not defined PY (
    pyw -3 --version >nul 2>&1
    if not errorlevel 1 set "PY=pyw -3"
)

if not defined PY (
    pythonw --version >nul 2>&1
    if not errorlevel 1 set "PY=pythonw"
)

if not defined PY (
    python --version >nul 2>&1
    if not errorlevel 1 set "PY=python"
)

if not defined PY goto NOPYTHON

start "Арсенал" %PY% "%~dp0main.py"
exit /b 0


:NOTUNPACKED
echo.
echo   Рядом нет файла main.py.
echo   Распакуйте архив целиком и запускайте этот файл
echo   из распакованной папки, а не из архива.
echo.
pause
exit /b 1


:NOPYTHON
echo.
echo   Не удалось найти Python на компьютере.
echo.
echo   Что делать:
echo     1. Установите Python с сайта python.org
echo     2. При установке отметьте галочку "Add Python to PATH"
echo     3. Запустите файл УСТАНОВКА.bat - он поставит библиотеки
echo.
pause
exit /b 1
