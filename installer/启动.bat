@echo off
rem ===========================================================================
rem  Windows Error Translator - launch
rem  Author: fidoshuima  |  MIT License
rem  Pure ASCII on purpose (cmd.exe parses .bat with the OEM code page).
rem
rem  Use this if double-clicking the .exe does nothing: it keeps a console
rem  window open so any error message is visible instead of vanishing.
rem ===========================================================================
setlocal
cd /d "%~dp0"

set "APP="
for %%F in ("%~dp0*.exe") do (
    if not defined APP set "APP=%%~fF"
)
if not defined APP (
    echo.
    echo   [X] No .exe found next to this script.
    echo       The program folder must stay together - do not move the .exe alone.
    echo.
    pause
    exit /b 1
)

echo Starting "%APP%" ...
echo.
"%APP%"
echo.
echo Program exited with code %ERRORLEVEL%.
pause
