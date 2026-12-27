# Builds ViCodeSound.exe (Windows x64).
# Requirements: pip install pyinstaller
#
#   powershell -ExecutionPolicy Bypass -File build_exe.ps1
#
# Output: dist\ViCodeSound\ViCodeSound.exe  (full folder, ~240 MB)
#
# Built with --console and the program hides its own console on startup:
# PyInstaller's --noconsole mode failed to start in this project.

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

python -m PyInstaller --noconfirm --clean --onedir --console `
    --name ViCodeSound `
    --paths "src" `
    --icon "assets\icon.ico" `
    --add-data "config.yaml;." `
    --add-data "logo.png;." `
    --add-data "assets\icon.png;assets" `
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
    "src\main.py"

Write-Host ""
Write-Host "Done: dist\ViCodeSound\ViCodeSound.exe"
