$ErrorActionPreference = "Stop"
$Backend = Split-Path -Parent $PSScriptRoot
$Repo = Split-Path -Parent $Backend
$Python = "$Backend\.venv\Scripts\python.exe"
if (-not (Test-Path $Python)) { throw "Run backend\scripts\setup.ps1 first." }

# Only ONE backend may run: two backends both pick up the same projects and spoil each other's renders.
$old = Get-CimInstance Win32_Process | Where-Object { $_.Name -eq "python.exe" -and $_.CommandLine -match "uvicorn" -and $_.CommandLine -match "app\.main:app" }
foreach ($process in $old) { try { Stop-Process -Id $process.ProcessId -Force -ErrorAction Stop } catch {} }
if ($old) { Start-Sleep -Seconds 2 }

# No --reload: it restarts the backend whenever a code file changes, which kills a render that is running.
Start-Process -FilePath $Python -ArgumentList "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000" -WorkingDirectory $Backend -WindowStyle Hidden

$frontendUp = Get-NetTCPConnection -LocalPort 5173 -State Listen -ErrorAction SilentlyContinue
if (-not $frontendUp) {
    Start-Process -FilePath "npm.cmd" -ArgumentList "run", "dev" -WorkingDirectory "$Repo\frontend" -WindowStyle Hidden
}
Write-Host "Backend: http://127.0.0.1:8000/docs"
Write-Host "Studio:  http://127.0.0.1:5173"
