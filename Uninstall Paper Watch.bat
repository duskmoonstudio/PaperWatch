@echo off
REM Removes the Paper Watch shortcuts and "Start with Windows". Your papers, PDFs and settings in "data" are kept.
cd /d "%~dp0"
if exist PaperWatch\PaperWatch.exe (start "" /wait "PaperWatch\PaperWatch.exe" --uninstall & echo Shortcuts removed.) else if exist .venv\Scripts\python.exe (.venv\Scripts\python desktop.py --uninstall) else (echo Paper Watch is not installed.)
echo To remove Paper Watch completely, quit it from the tray icon and delete this folder.
pause
