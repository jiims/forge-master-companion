@echo off
setlocal
set ADB=C:\platform-tools\adb.exe
set OUTDIR=%~dp0..\captures
if not exist "%OUTDIR%" mkdir "%OUTDIR%"
if "%~1"=="" (
    echo Usage: shot.bat ^<name^>
    echo Example: shot.bat tr_item_popup
    pause
    exit /b 1
)
"%ADB%" exec-out screencap -p > "%OUTDIR%\%~1.png"
for %%A in ("%OUTDIR%\%~1.png") do set SIZE=%%~zA
if %SIZE% LSS 10000 (
    echo Capture failed. Check that the device is connected and unlocked.
    exit /b 1
)
echo Saved: %OUTDIR%\%~1.png
endlocal
