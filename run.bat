@echo off
chcp 65001 >nul
cd /d "%~dp0"
title ViCodeSound

if not exist ".venv\Scripts\python.exe" (
  echo No existe el entorno .venv.
  echo Ejecuta setup.bat una vez y vuelve a abrir este archivo.
  pause
  exit /b 1
)

if not exist logs mkdir logs
set "PY=.venv\Scripts\python.exe"
set n=0

:loop
"%PY%" main.py
if errorlevel 1 goto crash
exit /b 0

:crash
set /a n+=1
echo %date% %time% cierre inesperado %n% >> logs\restarts.txt
if %n% geq 5 (
  echo Demasiados fallos seguidos. Revisa logs\session.log
  pause
  exit /b 1
)
timeout /t 3 >nul
goto loop
