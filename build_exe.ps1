# Compila ViCodeSound.exe (Windows x64).
# Requiere: pip install pyinstaller
#
#   powershell -ExecutionPolicy Bypass -File build_exe.ps1
#
# Resultado: dist\ViCodeSound\ViCodeSound.exe  (carpeta completa, ~240 MB)
#
# Se compila con --console y el propio programa oculta la consola al arrancar:
# el modo --noconsole de PyInstaller fallaba al iniciar en este proyecto.

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

python -m PyInstaller --noconfirm --clean --onedir --console `
    --name ViCodeSound `
    --icon "assets\icon.ico" `
    --add-data "config.yaml;." `
    --add-data "logo.png;." `
    --add-data "profiles\ddj-400.yaml;profiles" `
    --collect-all imageio_ffmpeg `
    --collect-all pyaudiowpatch `
    --collect-all soundcard `
    --hidden-import mido.backends.rtmidi `
    --hidden-import glcontext `
    --hidden-import psutil `
    --exclude-module tkinter `
    --exclude-module matplotlib `
    --exclude-module IPython `
    "main.py"

Write-Host ""
Write-Host "Listo: dist\ViCodeSound\ViCodeSound.exe"
