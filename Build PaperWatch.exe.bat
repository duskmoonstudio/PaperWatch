@echo off
REM Builds PaperWatch.exe and its installer, PaperWatch-Setup-<version>.exe (no Python needed to run them afterwards).
title Building PaperWatch.exe
cd /d "%~dp0"
echo.
echo  Building PaperWatch.exe - this takes 3-5 minutes the first time.
echo.
where python >nul 2>nul || (
  echo  Python is needed once, to build the program. Install Python 3.10 or newer from
  echo  https://www.python.org/downloads/ and tick "Add python.exe to PATH". Then run this file again.
  pause & exit /b 1
)
tasklist /fi "imagename eq PaperWatch.exe" | find /i "PaperWatch.exe" >nul && (
  echo  PaperWatch.exe is running. Quit it from the tray icon first, then run this file again.
  pause & exit /b 1
)
if not exist .buildenv (
  python -m venv .buildenv || (echo  Could not create the build environment. & pause & exit /b 1)
)
echo  Installing components ...
.buildenv\Scripts\python -m pip install -q --upgrade pip >nul 2>nul
.buildenv\Scripts\python -m pip install -q -r requirements.txt -r requirements-desktop.txt pyinstaller || (
  echo  Installing components failed - check the internet connection and run this file again.
  pause & exit /b 1
)
echo  Adding Paper Watch's own window (WebView2) ...
.buildenv\Scripts\python -m pip install -q "pywebview>=5.0" >nul 2>nul || (
  echo  Note: the window component could not be installed for this Python version.
  echo  Paper Watch will open in an Edge/Chrome app window instead. Everything else works.
)
echo  Building ...
.buildenv\Scripts\python -m PyInstaller --noconfirm --clean --log-level WARN --distpath . --workpath .build paperwatch.spec || (
  echo  The build failed - the messages above say why.
  pause & exit /b 1
)
powershell -NoProfile -Command "Compress-Archive -Path PaperWatch -DestinationPath PaperWatch-windows.zip -Force" >nul 2>nul

echo  Making the installer ...
set "ISCC="
call :findiscc
if not defined ISCC (
  echo  Getting Inno Setup, the free tool that makes Windows installers ...
  winget install --id JRSoftware.InnoSetup -e --silent --accept-package-agreements --accept-source-agreements >nul 2>nul
  call :findiscc
)
if not defined ISCC goto noinstaller
del /q PaperWatch-Setup-*.exe >nul 2>nul
"%ISCC%" /Q "/DOldFolder=%~dp0." installer.iss
if errorlevel 1 goto noinstaller
set "SETUP="
for %%F in (PaperWatch-Setup-*.exe) do set "SETUP=%%F"
echo.
echo  Done.
echo    Installer:            %~dp0%SETUP%
echo    Portable version:     %~dp0PaperWatch-windows.zip  (no install; unzip and run)
echo.
echo  Starting the installer now. It can bring over the papers in this folder,
echo  and adds Paper Watch to Settings - Apps, so it can be uninstalled from there.
start "" "%SETUP%"
timeout /t 5 >nul
exit /b 0

:noinstaller
echo.
echo  The installer could not be made (Inno Setup is missing: get it free from https://jrsoftware.org/isdl.php
echo  and run this file again). The program itself is ready:
echo    Program:            %~dp0PaperWatch\PaperWatch.exe
echo    To copy elsewhere:  %~dp0PaperWatch-windows.zip
echo.
echo  Starting it now. The first start puts Paper Watch on your Desktop and in the Start Menu.
start "" "PaperWatch\PaperWatch.exe"
pause
exit /b 0

:findiscc
if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if exist "%ProgramFiles%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if exist "%LocalAppData%\Programs\Inno Setup 6\ISCC.exe" set "ISCC=%LocalAppData%\Programs\Inno Setup 6\ISCC.exe"
if exist "%ProgramFiles(x86)%\Inno Setup 7\ISCC.exe" set "ISCC=%ProgramFiles(x86)%\Inno Setup 7\ISCC.exe"
if exist "%ProgramFiles%\Inno Setup 7\ISCC.exe" set "ISCC=%ProgramFiles%\Inno Setup 7\ISCC.exe"
if exist "%LocalAppData%\Programs\Inno Setup 7\ISCC.exe" set "ISCC=%LocalAppData%\Programs\Inno Setup 7\ISCC.exe"
exit /b 0
