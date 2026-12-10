@echo off
chcp 65001 >nul
cd /d "%~dp0"
title ViCodeSound - instalación

where py >nul 2>nul
if errorlevel 1 (
  echo No encuentro el lanzador "py".
  echo Instala Python 3.12 desde https://www.python.org/downloads/ marcando "Add python.exe to PATH".
  pause
  exit /b 1
)

py -3.12 -c "import sys" >nul 2>nul
if errorlevel 1 (
  echo Necesitas Python 3.12 de 64 bits instalado.
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo Creando entorno virtual...
  py -3.12 -m venv .venv
)

call ".venv\Scripts\activate.bat"
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
if errorlevel 1 (
  echo.
  echo Fallo la instalacion de dependencias. Revisa tu conexion o el log de arriba.
  pause
  exit /b 1
)

echo.
echo Listo. Abre run.bat para iniciar ViCodeSound.
pause
