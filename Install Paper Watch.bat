@echo off
REM Installs Paper Watch as a desktop app: Desktop + Start Menu shortcuts, no console window.
title Installing Paper Watch
cd /d "%~dp0"
echo.
echo  Installing Paper Watch ...
echo.
where python >nul 2>nul || (
  echo  Python is not installed or not on PATH.
  echo  Install Python 3.10 or newer from https://www.python.org/downloads/
  echo  and tick "Add python.exe to PATH" on the first installer screen. Then run this file again.
  echo.
  pause & exit /b 1
)
if not exist .venv (
  echo  Setting up a private Python environment for Paper Watch ...
  python -m venv .venv || (echo  Could not create the Python environment. & pause & exit /b 1)
)
echo  Installing components (first time: a few minutes) ...
.venv\Scripts\python -m pip install -q --upgrade pip >nul 2>nul
.venv\Scripts\python -m pip install -q -r requirements.txt -r requirements-desktop.txt || (
  echo.
  echo  Installing components failed - check the internet connection and run this file again.
  pause & exit /b 1
)
echo  Adding Paper Watch's own window (WebView2) ...
.venv\Scripts\python -m pip install -q "pywebview>=5.0" >nul 2>nul || (
  echo  Note: the window component could not be installed for this Python version.
  echo  Paper Watch will open in an Edge/Chrome app window instead. Everything else works.
)
.venv\Scripts\python desktop.py --install || (echo  Could not create shortcuts. & pause & exit /b 1)
echo.
echo  Done. Paper Watch is on your Desktop and in the Start Menu.
echo  It is starting now ... If it does not appear, double-click "Troubleshoot Paper Watch.bat".
start "" .venv\Scripts\pythonw.exe desktop.py
timeout /t 5 >nul
