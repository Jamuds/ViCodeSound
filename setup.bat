@echo off
chcp 65001 >nul
cd /d "%~dp0"
title ViCodeSound - setup

where py >nul 2>nul
if errorlevel 1 (
  echo The "py" launcher was not found.
  echo Install Python 3.12 from https://www.python.org/downloads/ and tick "Add python.exe to PATH".
  pause
  exit /b 1
)

py -3.12 -c "import sys" >nul 2>nul
if errorlevel 1 (
  echo Python 3.12 (64-bit) is required.
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo Creating virtual environment...
  py -3.12 -m venv .venv
)

call ".venv\Scripts\activate.bat"
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
if errorlevel 1 (
  echo.
  echo Could not install the dependencies. Check your connection or the log above.
  pause
  exit /b 1
)

echo.
echo Done. Open run.bat to start ViCodeSound.
pause
