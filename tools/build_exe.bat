@echo off
cd /d "%~dp0.."
set "PYTHON=.venv\Scripts\python.exe"

if not exist "%PYTHON%" (
    echo Run ForgeMaster.bat once before building.
    pause
    exit /b 1
)

"%PYTHON%" -m pip install --quiet pyinstaller || exit /b 1
"%PYTHON%" -m PyInstaller ^
    --noconfirm ^
    --clean ^
    --windowed ^
    --name ForgeMaster ^
    --collect-all rapidocr ^
    --collect-all onnxruntime ^
    --add-data "forge_master/config/stats.yaml;forge_master/config" ^
    --add-data "forge_master/game/data/*.json;forge_master/game/data" ^
    --add-data "forge_master/ui/icons/*.svg;forge_master/ui/icons" ^
    --add-data "forge_master/ui/pictures/*;forge_master/ui/pictures" ^
    forge_master/__main__.py

echo.
echo Build finished: dist\ForgeMaster\ForgeMaster.exe
pause
