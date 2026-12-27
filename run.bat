@echo off
chcp 65001 >nul
cd /d "%~dp0"
title ViCodeSound

if not exist ".venv\Scripts\python.exe" (
  echo The .venv environment is missing.
  echo Run setup.bat once, then open this file again.
  pause
  exit /b 1
)

if not exist logs mkdir logs
set "PY=.venv\Scripts\python.exe"
set n=0

:loop
"%PY%" src\main.py
if errorlevel 1 goto crash
exit /b 0

:crash
set /a n+=1
echo %date% %time% unexpected exit %n% >> logs\restarts.txt
if %n% geq 5 (
  echo Too many consecutive failures. Check logs\session.log
  pause
  exit /b 1
)
timeout /t 3 >nul
goto loop
