@echo off
cd /d "%~dp0"
".venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean --distpath "build\dist_dir" "Video Switcher.spec"
if errorlevel 1 exit /b %errorlevel%
if exist "_internal" rmdir /s /q "_internal"
move /y "build\dist_dir\Video Switcher\Video Switcher.exe" "Video Switcher.exe" >nul
move /y "build\dist_dir\Video Switcher\_internal" "_internal" >nul
