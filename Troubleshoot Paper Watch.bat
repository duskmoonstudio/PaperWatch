@echo off
REM Checks the Paper Watch installation and starts it with all messages visible in this window.
title Paper Watch - troubleshooting
cd /d "%~dp0"
if exist PaperWatch\PaperWatch.exe (
  REM the program version: it opens its own window with the messages
  start "" /wait "PaperWatch\PaperWatch.exe" --diagnose
  exit /b 0
)
if not exist .venv\Scripts\python.exe (
  echo.
  echo  Paper Watch is not installed yet. Double-click "Install Paper Watch.bat" first.
  echo.
  pause & exit /b 1
)
echo  Making sure all components are installed ...
.venv\Scripts\python.exe -m pip install -q -r requirements.txt -r requirements-desktop.txt
.venv\Scripts\python.exe desktop.py --diagnose
echo.
echo  Paper Watch has stopped. If something went wrong, copy the messages above (or send data\paperwatch.log).
pause
