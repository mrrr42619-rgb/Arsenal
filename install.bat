@echo off
chcp 65001 >nul
title Арсенал - установка библиотек
cd /d "%~dp0"

rem ============================================================
rem   Ставит библиотеки для "Арсенала" в тот же Python, из
rem   которого потом запускается программа.
rem
rem   Если у вас несколько Python, запускайте этот файл из
rem   папки программы: тогда библиотеки встанут куда нужно.
rem ============================================================

set "PY="
if exist "%~dp0python_path.txt" set /p PY=<"%~dp0python_path.txt"
if defined PY if not exist "%PY%" set "PY="

if not defined PY if exist "%~dp0.venv\Scripts\python.exe" set "PY=%~dp0.venv\Scripts\python.exe"
if not defined PY if exist "%~dp0venv\Scripts\python.exe" set "PY=%~dp0venv\Scripts\python.exe"

if not defined PY (
    py -3 --version >nul 2>&1
    if not errorlevel 1 set "PY=py -3"
)
if not defined PY (
    python --version >nul 2>&1
    if not errorlevel 1 set "PY=python"
)
if not defined PY goto NOPYTHON

echo.
echo ============================================================
echo   Установка библиотек для "Арсенала"
echo ============================================================
echo   Использую Python: %PY%
echo.

echo [1/4] Обновляю pip...
%PY% -m pip install --upgrade pip

echo.
echo [2/4] Ставлю PyTorch (CPU-версия, ~200 МБ)...
echo       Это движок голоса Silero. Занимает пару минут.
%PY% -m pip install torch --index-url https://download.pytorch.org/whl/cpu

echo.
echo [3/4] Ставлю остальные библиотеки...
%PY% -m pip install -r requirements.txt

echo.
echo [4/4] Проверяю голос...
%PY% -c "import silero_voice; p,s=silero_voice.synthesize_pcm('Проверка'); print('ГОЛОС РАБОТАЕТ' if p else 'ОШИБКА')"

echo.
echo ============================================================
echo   Готово. Запуск:  Арсенал.bat
echo ============================================================
pause
exit /b 0

:NOPYTHON
echo.
echo   [!] Python не найден.
echo   Установите Python с сайта python.org с галочкой "Add Python to PATH",
echo   затем запустите УСТАНОВКА.bat - она поставит всё сама.
echo.
pause
exit /b 1
