@echo off
chcp 65001 >nul
title Арсенал - установка
cd /d "%~dp0"
color 0B

echo ============================================================
echo    АРСЕНАЛ - УСТАНОВКА
echo ============================================================
echo.

rem ---------- ищем Python ----------
set "PY="
if exist "%~dp0.venv\Scripts\python.exe" set "PY=%~dp0.venv\Scripts\python.exe"
if not defined PY if exist "%~dp0venv\Scripts\python.exe" set "PY=%~dp0venv\Scripts\python.exe"
if not defined PY (
    for /f "delims=" %%P in ('where python 2^>nul') do (
        if not defined PY set "PY=%%P"
    )
)

if not defined PY (
    echo   [!] Python не найден.
    echo.
    echo   Установите Python с сайта python.org
    echo   ВАЖНО: при установке отметьте "Add Python to PATH"
    echo.
    pause
    exit /b 1
)

echo   Python: %PY%
"%PY%" --version
echo.

rem ---------- библиотеки ----------
echo ------------------------------------------------------------
echo   Шаг 1 из 3: основные библиотеки
echo ------------------------------------------------------------
"%PY%" -m pip install --upgrade pip >nul 2>&1
"%PY%" -m pip install -r "%~dp0requirements.txt"
echo.

echo ------------------------------------------------------------
echo   Шаг 2 из 3: движок голоса (torch, ~200 МБ)
echo ------------------------------------------------------------
"%PY%" -c "import torch" >nul 2>&1
if errorlevel 1 (
    echo   Скачиваю torch, это займёт несколько минут...
    "%PY%" -m pip install torch --index-url https://download.pytorch.org/whl/cpu
) else (
    echo   torch уже установлен.
)
echo.

rem ---------- ярлык ----------
echo ------------------------------------------------------------
echo   Шаг 3 из 3: ярлык на рабочем столе
echo ------------------------------------------------------------
"%PY%" "%~dp0создать_ярлык.py"
echo.

echo ============================================================
echo    ГОТОВО
echo ============================================================
echo.
echo   Запускать так:
echo     - ярлык "Арсенал" на рабочем столе
echo     - или файл Арсенал.bat в этой папке
echo.
pause
