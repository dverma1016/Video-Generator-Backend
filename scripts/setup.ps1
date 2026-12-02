$ErrorActionPreference = "Stop"
$Backend = Split-Path -Parent $PSScriptRoot
$Repo = Split-Path -Parent $Backend

Write-Host "AI Story Video Studio - setup" -ForegroundColor Cyan
if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
    throw "Python 3.11+ is required. Install it from python.org, enable Add Python to PATH, then rerun this script."
}
try { python --version | Out-Null } catch { throw "The Python command is only a Microsoft Store alias or cannot run. Install Python 3.11+ from python.org and enable Add Python to PATH." }
if ($LASTEXITCODE -ne 0) { throw "Python cannot run. Disable the Microsoft Store app-execution alias and install Python 3.11+." }
if (-not (Get-Command node -ErrorAction SilentlyContinue)) {
    throw "Node.js 20+ is required. Install the current LTS release, then rerun this script."
}
if (-not (Test-Path "$Backend\.venv")) { python -m venv "$Backend\.venv" }
& "$Backend\.venv\Scripts\python.exe" -m pip install --upgrade pip
& "$Backend\.venv\Scripts\python.exe" -m pip install -r "$Backend\requirements.txt"
Push-Location "$Repo\frontend"
try { npm install } finally { Pop-Location }
if (-not (Test-Path "$Backend\.env")) { Copy-Item "$Backend\.env.example" "$Backend\.env" }
Write-Host "Application dependencies installed." -ForegroundColor Green
Write-Host "Next: install FFmpeg, put your API keys in backend\.env, then run backend\scripts\start.ps1. See README.md."
