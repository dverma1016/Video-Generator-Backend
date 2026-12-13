param(
    [switch]$OpenBrowser
)

$ErrorActionPreference = "Stop"
$Backend = Split-Path -Parent $PSScriptRoot
$Repo = Split-Path -Parent $Backend
$Python = "$Backend\.venv\Scripts\python.exe"
$FrontendModules = "$Repo\frontend\node_modules"

# First run stays one-command: install dependencies and create backend\.env when needed.
if (-not (Test-Path $Python) -or -not (Test-Path $FrontendModules) -or -not (Test-Path "$Backend\.env")) {
    Write-Host "First start: installing the missing dependencies..." -ForegroundColor Cyan
    & "$PSScriptRoot\setup.ps1"
}
if (-not (Test-Path $Python)) { throw "Backend setup failed: Python environment was not created." }
if (-not (Get-Command npm.cmd -ErrorAction SilentlyContinue)) { throw "Node.js is required. Install Node.js 20+ and run start.bat again." }

function Wait-ForPort {
    param(
        [int]$Port,
        [string]$Name,
        [System.Diagnostics.Process]$Process,
        [int]$TimeoutSeconds = 45
    )

    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    do {
        if ($Process -and $Process.HasExited) {
            throw "$Name stopped during startup (exit code $($Process.ExitCode))."
        }
        if (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue) {
            return
        }
        Start-Sleep -Milliseconds 250
    } while ((Get-Date) -lt $deadline)

    throw "$Name did not start on port $Port within $TimeoutSeconds seconds."
}

# Only ONE backend may run: two backends both pick up the same projects and spoil each other's renders.
$old = Get-CimInstance Win32_Process | Where-Object { $_.Name -eq "python.exe" -and $_.CommandLine -match "uvicorn" -and $_.CommandLine -match "app\.main:app" }
foreach ($process in $old) { try { Stop-Process -Id $process.ProcessId -Force -ErrorAction Stop } catch {} }
if ($old) { Start-Sleep -Seconds 2 }

# No --reload: it restarts the backend whenever a code file changes, which kills a render that is running.
$backendProcess = Start-Process -FilePath $Python -ArgumentList "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000" -WorkingDirectory $Backend -WindowStyle Hidden -PassThru
Wait-ForPort -Port 8000 -Name "Backend" -Process $backendProcess

$frontendUp = Get-NetTCPConnection -LocalPort 5173 -State Listen -ErrorAction SilentlyContinue
if (-not $frontendUp) {
    $frontendProcess = Start-Process -FilePath "npm.cmd" -ArgumentList "run", "dev" -WorkingDirectory "$Repo\frontend" -WindowStyle Hidden -PassThru
    Wait-ForPort -Port 5173 -Name "Frontend" -Process $frontendProcess
}
Write-Host "Backend: http://127.0.0.1:8000/docs"
Write-Host "Studio:  http://127.0.0.1:5173"
Write-Host "Studio is ready." -ForegroundColor Green

if ($OpenBrowser) {
    Start-Process "http://127.0.0.1:5173"
}
