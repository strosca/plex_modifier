@echo off
rem Kodi Modifier unter Windows starten. Einfach doppelklicken.
setlocal
cd /d "%~dp0"
title Kodi Modifier

set "PY="
py -3 -c "import sys; sys.exit(sys.version_info < (3, 9))" >nul 2>&1 && set "PY=py -3"
if not defined PY python -c "import sys; sys.exit(sys.version_info < (3, 9))" >nul 2>&1 && set "PY=python"
if defined PY goto ffmpeg

echo Python fehlt noch, das braucht der Kodi Modifier zum Laufen.
where winget >nul 2>&1 || goto nopython
choice /c JN /m "Jetzt installieren"
if errorlevel 2 goto nopython
winget install -e --id Python.Python.3.13 --scope user
echo.
echo Wenn die Installation geklappt hat: Fenster schliessen und start.bat noch einmal oeffnen.
pause
exit /b

:nopython
echo.
echo Python bitte von https://www.python.org/downloads/ installieren,
echo dabei "Add python.exe to PATH" ankreuzen. Danach start.bat noch einmal oeffnen.
pause
exit /b 1

:ffmpeg
if exist "%LOCALAPPDATA%\Kodi Modifier\ffmpeg-gefragt" goto run
where ffprobe >nul 2>&1 && goto run
if exist "%LOCALAPPDATA%\Microsoft\WinGet\Links\ffprobe.exe" goto run
where winget >nul 2>&1 || goto run
echo Mit ffmpeg erkennt das Programm Laufzeit und Aufloesung und zeigt Standbilder. (empfohlen)
choice /c JN /m "ffmpeg jetzt installieren"
if not errorlevel 2 winget install -e --id Gyan.FFmpeg
if not exist "%LOCALAPPDATA%\Kodi Modifier" mkdir "%LOCALAPPDATA%\Kodi Modifier"
echo.>"%LOCALAPPDATA%\Kodi Modifier\ffmpeg-gefragt"

:run
%PY% start.py
if errorlevel 1 pause
