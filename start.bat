@echo off
rem ===========================================================================
rem  Windows Error Translator - launcher
rem  Author: fidoshuima  |  MIT License
rem
rem  NOTE: this file is intentionally pure ASCII.
rem  cmd.exe parses .bat files with the active OEM code page (936 on zh-CN).
rem  Any UTF-8 Chinese text here would be decoded as GBK and shift the byte
rem  boundaries, which silently corrupts following lines (e.g. "exit" -> "xit").
rem  All Chinese output is emitted through PowerShell -EncodedCommand below.
rem ===========================================================================
setlocal
cd /d "%~dp0"

where /q pythonw.exe
if not errorlevel 1 goto run_pythonw

where /q pyw.exe
if not errorlevel 1 goto run_pyw

goto no_python

:run_pythonw
start "" pythonw.exe "%~dp0app.py"
exit /b 0

:run_pyw
start "" pyw.exe -3 "%~dp0app.py"
exit /b 0

:no_python
powershell -NoProfile -ExecutionPolicy Bypass -EncodedCommand VwByAGkAdABlAC0ASABvAHMAdAAgACIAIgAKAFcAcgBpAHQAZQAtAEgAbwBzAHQAIAAiACAAIABbAFgAXQAgAKFsCWd+YjBSIABQAHkAdABoAG8AbgACMCIAIAAtAEYAbwByAGUAZwByAG8AdQBuAGQAQwBvAGwAbwByACAAUgBlAGQACgBXAHIAaQB0AGUALQBIAG8AcwB0ACAAIgAiAAoAVwByAGkAdABlAC0ASABvAHMAdAAgACIAIAAgACxnb4/2TupTAJeBiSAAUAB5AHQAaABvAG4AIAAzAC4AMQAwACAAFmL0ZtiaSHIsZwz/DU4Al4GJiVvFiPtOVU8sewlOuWWTXgIwIgAKAFcAcgBpAHQAZQAtAEgAbwBzAHQAIAAiACIACgBXAHIAaQB0AGUALQBIAG8AcwB0ACAAIgAgACAAC059jzBXQFca/2gAdAB0AHAAcwA6AC8ALwB3AHcAdwAuAHAAeQB0AGgAbwBuAC4AbwByAGcALwBkAG8AdwBuAGwAbwBhAGQAcwAvAHcAaQBuAGQAbwB3AHMALwAiAAoAVwByAGkAdABlAC0ASABvAHMAdAAgACIAIAAgAIlbxYj2ZfeL/lIJkCAAQQBkAGQAIABwAHkAdABoAG8AbgAuAGUAeABlACAAdABvACAAUABBAFQASAAgAAz/xYiMW82RsGXMU/tRLGeHZfZOc1PvUwIwIgAKAFcAcgBpAHQAZQAtAEgAbwBzAHQAIAAiACIACgBXAHIAaQB0AGUALQBIAG8AcwB0ACAAIgAgACAAglmcZ254mlvyXc9+xYiGTgz/94sodQwwL1SoUi0AA4zViy4AYgBhAHQADTALd3dRU0+lYhmVAjAiAAoAVwByAGkAdABlAC0ASABvAHMAdAAgACIAIgA=
pause
exit /b 1