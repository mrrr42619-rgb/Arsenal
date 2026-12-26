@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion
title Проверка Яндекс Музыки
cd /d "%~dp0"
set "REPORT=%~dp0MUSIC_REPORT.txt"
set "IDS=%TEMP%\music_ids.txt"

echo Проверяю Яндекс Музыку...
echo Ничего не удаляю. Отчёт появится рядом с этим файлом.
echo.

> "%REPORT%" echo ОТЧЁТ О ЯНДЕКС МУЗЫКЕ
>> "%REPORT%" echo Собран: %DATE% %TIME%
>> "%REPORT%" echo.

rem ---------- 0. если рядом лежат файлы Арсенала - ставим их ----------
>> "%REPORT%" echo [0] ОБНОВЛЕНИЕ ФАЙЛОВ АРСЕНАЛА
if exist "%~dp0music.py" (
    if exist "%~dp0Арсенал\music.py" (
        copy /y "%~dp0music.py" "%~dp0Арсенал\music.py" >nul 2>&1
        >> "%REPORT%" echo music.py скопирован в папку Арсенал
    ) else (
        >> "%REPORT%" echo рядом есть music.py, но папки Арсенал нет - копирую вручную не буду
    )
)
for %%d in ("%~dp0..\Арсенал" "C:\Users\%USERNAME%\AppData\Local\Programs\Арсенал" "C:\Арсенал") do (
    if exist "%%~d\main.py" (
        >> "%REPORT%" echo Папка Арсенала: %%~d
        if exist "%~dp0music.py" (
            copy /y "%~dp0music.py" "%%~d\music.py" >nul 2>&1 && >> "%REPORT%" echo    music.py обновлён
            if exist "%~dp0console_ui.py" copy /y "%~dp0console_ui.py" "%%~d\console_ui.py" >nul 2>&1 && >> "%REPORT%" echo    console_ui.py обновлён
            if exist "%~dp0main.py" copy /y "%~dp0main.py" "%%~d\main.py" >nul 2>&1 && >> "%REPORT%" echo    main.py обновлён
            if exist "%~dp0config.py" copy /y "%~dp0config.py" "%%~d\config.py" >nul 2>&1 && >> "%REPORT%" echo    config.py обновлён
        )
    )
)
>> "%REPORT%" echo.

rem ---------- 1. ярлыки ----------
>> "%REPORT%" echo [1] ЯРЛЫКИ И КОРОТКИЕ ИМЕНА ПРОГРАММ
reg query "HKCU\Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\.lnk" >nul 2>&1
reg query "HKCR\yandexmusic" >> "%REPORT%" 2>&1
reg query "HKCR\yandex-music" >> "%REPORT%" 2>&1
>> "%REPORT%" echo.

rem ---------- 2. приложения ----------
>> "%REPORT%" echo [2] ПРИЛОЖЕНИЯ, КОТОРЫЕ ЗНАЕТ WINDOWS
powershell -NoProfile -Command "Get-StartApps | Where-Object { $_.AppID -like '*usic*' -or $_.AppID -like '*andex*' } | ForEach-Object { $_.AppID }" > "%IDS%" 2>>"%REPORT%"
type "%IDS%" >> "%REPORT%" 2>nul
>> "%REPORT%" echo.

rem ---------- 3. процессы до пробы ----------
>> "%REPORT%" echo [3] ПРОЦЕССЫ ДО ПРОБЫ
tasklist /FI "IMAGENAME eq y.music.exe" | find /i "y.music.exe" >nul && (
    >> "%REPORT%" echo ВНИМАНИЕ: y.music.exe уже запущен - сначала закройте его
    >> "%REPORT%" echo (Диспетчер задач - Снять задачу), иначе проба путается.
) || (>> "%REPORT%" echo y.music.exe не запущен - проба будет честной)
>> "%REPORT%" echo.

rem ---------- 4. проба запуска ----------
>> "%REPORT%" echo [4] ПРОБА ЗАПУСКА (с проверкой, что именно запустилось)
set "FOUND="
for /f "usebackq delims=" %%i in ("%IDS%") do (
    if not "%%i"=="" (
        >> "%REPORT%" echo Пробую: %%i
        powershell -NoProfile -Command "Start-Process ('shell:AppsFolder' + [char]92 + '%%i')" > "%TEMP%\err.txt" 2>&1
        timeout /t 6 /nobreak >nul
        set "HIT="
        for /f "tokens=1 delims=," %%p in ('tasklist /FO CSV /NH /FI "IMAGENAME eq y.music.exe"') do set "HIT=%%~p"
        if defined HIT (
            >> "%REPORT%" echo    РАБОТАЕТ! запустился y.music.exe
            >> "%REPORT%" echo    НУЖЕН ИДЕНТИФИКАТОР: %%i
            set "FOUND=1"
        ) else (
            for /f "tokens=1 delims=," %%p in ('tasklist /FO CSV /NH /FI "IMAGENAME eq ApplicationFrameHost.exe"') do set "HOST=%%~p"
            if defined HOST (
                >> "%REPORT%" echo    окно появилось через ApplicationFrameHost - возможно сработало
                >> "%REPORT%" echo    ВОЗМОЖНЫЙ ИДЕНТИФИКАТОР: %%i
            ) else (
                >> "%REPORT%" echo    не вышло
                type "%TEMP%\err.txt" >> "%REPORT%" 2>nul
            )
        )
    )
)

rem ---------- 4б. перебор имён внутри известного пакета ----------
>> "%REPORT%" echo.
>> "%REPORT%" echo [4б] ПЕРЕБОР ИМЁН ВНУТРИ ПАКЕТА A025C540.Yandex.Music_vfvw9svesycw6
for %%n in (App Application YandexMusic YandexMusicApp App2 FullTrustApp) do (
    set "AID=A025C540.Yandex.Music_vfvw9svesycw6!%%n"
    >> "%REPORT%" echo Пробую: !AID!
    powershell -NoProfile -Command "Start-Process ('shell:AppsFolder' + [char]92 + '!AID!')" > "%TEMP%\err.txt" 2>&1
    timeout /t 5 /nobreak >nul
    set "HIT="
    for /f "tokens=1 delims=," %%p in ('tasklist /FO CSV /NH /FI "IMAGENAME eq y.music.exe"') do set "HIT=%%~p"
    if defined HIT (
        >> "%REPORT%" echo    РАБОТАЕТ! НУЖЕН ИДЕНТИФИКАТОР: !AID!
        set "FOUND=1"
    ) else (>> "%REPORT%" echo    не вышло)
)
>> "%REPORT%" echo.

rem ---------- 5. запуск по пути к файлу ----------
>> "%REPORT%" echo [5] ЗАПУСК ПО ПУТИ К ФАЙЛУ (проверяем, работает ли вообще)
set "EXE=C:\Program Files\WindowsApps\A025C540.Yandex.Music_4.54.8517.0_x64__vfvw9svesycw6\Y.Music.exe"
if exist "%EXE%" (
    >> "%REPORT%" echo Файл найден: %EXE%
    start "" "%EXE%"
    timeout /t 8 /nobreak >nul
    set "HIT="
    for /f "tokens=1 delims=," %%p in ('tasklist /FO CSV /NH /FI "IMAGENAME eq y.music.exe"') do set "HIT=%%~p"
    if defined HIT (>> "%REPORT%" echo    ЗАПУСТИЛСЯ по пути - значит можно запускать файлом)
    if not defined HIT (>> "%REPORT%" echo    по пути не запустился - ожидаемо для магазинных приложений)
) else (>> "%REPORT%" echo Файл не найден: %EXE%)
>> "%REPORT%" echo.

rem ---------- 6. настройки ----------
>> "%REPORT%" echo [6] НАСТРОЙКИ АРСЕНАЛА
for %%d in ("%~dp0..\Арсенал" "C:\Users\%USERNAME%\AppData\Local\Programs\Арсенал" "C:\Арсенал" "%~dp0") do (
    if exist "%%~d\arsenal_config.json" (
        >> "%REPORT%" echo Из папки: %%~d
        findstr /i "music_" "%%~d\arsenal_config.json" >> "%REPORT%" 2>&1
    )
)
>> "%REPORT%" echo.

>> "%REPORT%" echo ГОТОВО. Пришлите этот файл разработчику.

echo.
echo Готово. Отчёт: %REPORT%
echo Пришлите его мне.
echo.
start "" notepad "%REPORT%"
pause