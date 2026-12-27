@echo off
setlocal
cd /d "%~dp0" 2>nul
title ForgeMaster (show errors)
if not exist "%~dp0python\python.exe" goto :not_unzipped
if not exist "%~dp0forge_master\__main__.py" goto :not_unzipped
echo Starting ForgeMaster. Errors will appear in this window.
echo.
"%~dp0python\python.exe" -X faulthandler -m forge_master %*
echo.
echo ForgeMaster ended with code %errorlevel%.
pause
exit /b 0

:not_unzipped
echo.
echo ForgeMaster cannot find its files next to this launcher.
echo.
echo If you opened it from inside the zip: right-click the zip, choose "Extract All...",
echo then start it from the extracted folder.
echo.
pause
exit /b 1
