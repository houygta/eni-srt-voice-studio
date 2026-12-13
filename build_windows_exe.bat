@echo off
title Build ENI SRT Voice Studio (Windows EXE)
cd /d "%~dp0"

echo [1/2] Installing/Checking PyInstaller...
pip install pyinstaller PySide6 edge-tts

echo [2/2] Building EXE with PyInstaller...
pyinstaller --noconfirm --clean ^
    --onefile --windowed ^
    --name "ENI_SRT_Voice_Studio" ^
    --icon "logo.ico" ^
    --hidden-import "edge_tts" ^
    --hidden-import "license_manager" ^
    --hidden-import "srt_tts_engine" ^
    --hidden-import "srt_tts_app" ^
    main.py

echo.
echo Done! Output: dist\ENI_SRT_Voice_Studio.exe
echo Now open installer.iss in Inno Setup to create the Windows Setup Installer!
pause
