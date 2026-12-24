# Build standalone R Control.exe (v3.0.0) with Liquid Glass GUI & Gold R Icon
$ErrorActionPreference = "Stop"

Write-Host "=== Setting up virtual environment ===" -ForegroundColor Cyan
if (-not (Test-Path ".venv")) {
    python -m venv .venv
}
.\.venv\Scripts\Activate.ps1

Write-Host "=== Installing dependencies ===" -ForegroundColor Cyan
python -m pip install --upgrade pip
pip install -r requirements.txt

Write-Host "=== Building R Control.exe ===" -ForegroundColor Cyan
pyinstaller `
    --noconfirm `
    --onefile `
    --windowed `
    --icon "r_control.ico" `
    --name "R Control" `
    --add-data "static;static" `
    --add-data "r_control.ico;." `
    --hidden-import "uvicorn.logging" `
    --hidden-import "uvicorn.protocols.http.auto" `
    --hidden-import "uvicorn.protocols.websockets.auto" `
    --hidden-import "uvicorn.lifespan.on" `
    --hidden-import "pystray._win32" `
    --hidden-import "paramiko" `
    --collect-submodules "paramiko" `
    r_control_app.py

Write-Host ""
Write-Host "Build complete! Your R Control desktop app is ready at:" -ForegroundColor Green
Write-Host '  dist\R Control.exe' -ForegroundColor Yellow
