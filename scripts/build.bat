@echo off
rem Build Bindu.exe: install requirements, test, package, install, back up.
setlocal
set VERSION=0.1.0
cd /d "%~dp0.."

if not exist .venv\Scripts\activate.bat (
    echo No virtual environment. Run: py -3.11 -m venv .venv
    exit /b 1
)
call .venv\Scripts\activate.bat

echo [1/5] Installing requirements
pip install -r requirements-dev.txt || exit /b 1

echo [2/5] Running tests
pytest -q || (echo Tests failed, build stopped. & exit /b 1)

echo [3/5] Packaging with PyInstaller
rem Fetch the wake-word and Whisper models first so the package works offline.
python -m bindu --download-models || exit /b 1
set ICON=
if exist assets\icons\bindu.ico set ICON=--icon assets\icons\bindu.ico
pyinstaller --noconfirm --clean --onedir --windowed --name Bindu %ICON% ^
    --add-data "config;config" --add-data "assets;assets" ^
    --collect-all openwakeword --collect-all faster_whisper ^
    --collect-binaries ctranslate2 --collect-binaries onnxruntime ^
    --hidden-import pystray._win32 ^
    --hidden-import pynput.keyboard._win32 --hidden-import pynput.mouse._win32 ^
    bindu\__main__.py || exit /b 1

echo [4/5] Installing to %LOCALAPPDATA%\Programs\Bindu
tasklist /FI "IMAGENAME eq Bindu.exe" | find /I "Bindu.exe" >nul && (echo Bindu is running: quit it from the tray icon, then run this again. & exit /b 1)
robocopy dist\Bindu "%LOCALAPPDATA%\Programs\Bindu" /MIR /R:3 /W:2 /NFL /NDL /NJH /NJS >nul
if errorlevel 8 (echo Copy failed. & exit /b 1)

echo [5/5] Backup zip
powershell -NoProfile -Command "Compress-Archive -Path dist\Bindu -DestinationPath Bindu-%VERSION%.zip -Force" || exit /b 1

echo Done: %LOCALAPPDATA%\Programs\Bindu\Bindu.exe
endlocal
