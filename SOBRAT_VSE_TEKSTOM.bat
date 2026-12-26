@echo off
title Sborka proekta v tekst
cd /d "%~dp0"
echo.
echo Sobiraiu proekt v odin tekstovyi fail...
echo.

py -3 "%~dp0SOBRAT_VSE_TEKSTOM.py"
if not errorlevel 9009 if not errorlevel 1 goto end

echo.
echo Probuiu cherez python...
python "%~dp0SOBRAT_VSE_TEKSTOM.py"

:end
echo.
echo Gotovo. Fail(y) PROEKT_TEKSTOM*.txt lezhat riadom s etim bat.
pause >nul
