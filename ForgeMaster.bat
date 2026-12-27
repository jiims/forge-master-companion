@echo off
setlocal enabledelayedexpansion
cd /d "%~dp0"
title Forge Master Auto Equip

set "PYTHON=.venv\Scripts\python.exe"
if exist "%PYTHON%" goto :dependencies

call :locate_python
if not defined PYCMD (
    echo Python is missing. Installing it now, this can take a few minutes...
    call :install_python
    call :locate_python
)
if not defined PYCMD goto :no_python

echo Preparing the Python environment for the first run...
%PYCMD% -m venv .venv >nul
if not exist "%PYTHON%" goto :no_python

:dependencies
"%PYTHON%" -c "import PySide6, onnxruntime, cv2, yaml" >nul 2>nul && goto :tools
echo Installing dependencies. This happens only once and can take a few minutes...
"%PYTHON%" -m pip install --upgrade pip --quiet
"%PYTHON%" -m pip install --quiet -r requirements.txt
if errorlevel 1 goto :install_failed

:tools
call :ensure_scrcpy
echo Starting Forge Master Auto Equip...
"%PYTHON%" -m forge_master
if errorlevel 1 pause
exit /b 0

:locate_python
set "PYCMD="
py -3 --version >nul 2>nul && set "PYCMD=py -3"
if defined PYCMD exit /b 0
for /f "delims=" %%P in ('dir /b /s "%LOCALAPPDATA%\Programs\Python\Python3*\python.exe" 2^>nul') do (
    if not defined PYCMD set PYCMD="%%P"
)
if defined PYCMD exit /b 0
python --version >nul 2>nul && set "PYCMD=python"
exit /b 0

:install_python
where winget >nul 2>nul || exit /b 1
winget install --id Python.Python.3.12 -e --scope user --silent ^
    --accept-package-agreements --accept-source-agreements --disable-interactivity >nul 2>nul
exit /b 0

:ensure_scrcpy
where scrcpy >nul 2>nul && exit /b 0
for /f "delims=" %%S in ('dir /b /s "%LOCALAPPDATA%\Microsoft\WinGet\Packages\scrcpy.exe" 2^>nul') do exit /b 0
where winget >nul 2>nul || exit /b 0
echo Installing scrcpy, which also provides adb...
winget install --id Genymobile.scrcpy -e --silent ^
    --accept-package-agreements --accept-source-agreements --disable-interactivity >nul 2>nul
exit /b 0

:no_python
echo.
echo Python could not be installed automatically.
echo Install it from https://www.python.org/downloads/, tick "Add python.exe to PATH",
echo then run this file again.
echo.
pause
exit /b 1

:install_failed
echo.
echo The dependencies could not be installed. Check your internet connection and try again.
echo.
pause
exit /b 1
