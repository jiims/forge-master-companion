@echo off
setlocal
set ADB=C:\platform-tools\adb.exe
for /f "delims=" %%i in ('dir /b /s "%LOCALAPPDATA%\Microsoft\WinGet\Packages\scrcpy.exe" 2^>nul') do set SCRCPY=%%i
if not defined SCRCPY (
    echo scrcpy not found. Run: winget install Genymobile.scrcpy
    pause
    exit /b 1
)
"%ADB%" start-server
"%SCRCPY%" --window-title "Forge Master" --max-size 1024 --stay-awake --window-x 40 --window-y 40
endlocal
