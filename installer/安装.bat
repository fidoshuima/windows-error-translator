@echo off
rem ===========================================================================
rem  Windows Error Translator - installer
rem  Author: fidoshuima  |  MIT License
rem
rem  Why a .bat instead of a Setup.exe:
rem  A single-file Setup.exe has to unpack itself into %TEMP% before it can run.
rem  On some machines that unpack step is blocked (policy, antivirus, redirected
rem  temp) and the only thing the user sees is "Could not create temporary
rem  directory". This script simply calls the app that is already sitting next
rem  to it - nothing is unpacked, so there is nothing to block.
rem
rem  NOTE: keep this file pure ASCII. cmd.exe parses .bat with the OEM code page
rem  (936 on zh-CN); UTF-8 Chinese here would shift byte boundaries and corrupt
rem  the following lines.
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
    echo       Keep this file inside the program folder.
    echo.
    pause
    exit /b 1
)

echo.
echo   Installing Windows Error Translator ...
echo.
"%APP%" --install
if errorlevel 1 (
    echo.
    echo   [X] Install failed. See the message above.
    echo.
    pause
    exit /b 1
)

echo.
echo   Done. A shortcut has been created on your desktop and in the start menu.
echo   You can close this window and launch the app from there.
echo.
pause
exit /b 0
