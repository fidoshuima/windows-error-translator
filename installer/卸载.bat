@echo off
rem ===========================================================================
rem  Windows Error Translator - uninstaller
rem  Author: fidoshuima  |  MIT License
rem  Pure ASCII on purpose: cmd.exe parses .bat with the OEM code page,
rem  so any UTF-8 Chinese here would shift byte boundaries and corrupt
rem  the following lines. See the install script for the full explanation.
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
    echo.
    pause
    exit /b 1
)

echo.
echo   Uninstalling Windows Error Translator ...
echo.
"%APP%" --uninstall
echo.
echo   Your history and settings are kept in:
echo     %%LOCALAPPDATA%%\WindowsErrorTranslator
echo   Delete that folder manually if you want a clean wipe.
echo.
pause
exit /b 0
