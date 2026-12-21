@echo off
REM Baut MP3-Pfluecker.exe (eine einzige Datei) im Unterordner "dist".
REM Voraussetzung: Python 3.10+ von python.org (mit "Add to PATH").
cd /d "%~dp0"
py -m pip install --upgrade pyinstaller openpyxl || goto :fehler
py -m PyInstaller --noconfirm --onefile --windowed --name MP3-Pfluecker --icon=.\assets\AudioPfluecker.ico --add-data "assets\AudioPfluecker.ico;assets" mp3_pfluecker.py || goto :fehler
echo.
echo Fertig: %~dp0dist\MP3-Pfluecker.exe
pause
exit /b 0
:fehler
echo Es ist ein Fehler aufgetreten.
pause
exit /b 1
