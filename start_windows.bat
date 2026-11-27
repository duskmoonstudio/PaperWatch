@echo off
REM Paper Watch launcher (Windows). Double-click to start; keep this window open while you use the app.
title Paper Watch - keep this window open
cd /d "%~dp0"
where python >nul 2>nul || (
  echo.
  echo  Python is not installed or not on PATH.
  echo  Install Python 3.10 or newer from https://www.python.org/downloads/
  echo  and tick "Add python.exe to PATH" on the first installer screen. Then run this file again.
  echo.
  pause & exit /b 1
)
if not exist .venv (
  echo First run: setting up Python environment, this takes a minute or two...
  python -m venv .venv || (echo Could not create the Python environment. & pause & exit /b 1)
  .venv\Scripts\python -m pip install -q -r requirements.txt || (echo Installing packages failed - check the internet connection. & pause & exit /b 1)
)
REM open the browser a few seconds after the app has started
start "" cmd /c "timeout /t 4 /nobreak >nul & start http://localhost:5055"
.venv\Scripts\python app.py %*
echo.
echo Paper Watch has stopped.
pause
