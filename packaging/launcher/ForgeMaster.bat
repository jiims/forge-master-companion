@echo off
setlocal
cd /d "%~dp0" 2>nul
if not exist "%~dp0python\pythonw.exe" goto :not_unzipped
if not exist "%~dp0forge_master\__main__.py" goto :not_unzipped
start "" "%~dp0python\pythonw.exe" -m forge_master %*
exit /b 0

:not_unzipped
echo.
echo ForgeMaster cannot find its files next to this launcher.
echo.
echo If you opened it from inside the zip: right-click the zip, choose "Extract All...",
echo then start ForgeMaster.bat from the extracted folder.
echo.
pause
exit /b 1
