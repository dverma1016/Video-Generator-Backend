$ErrorActionPreference = "Continue"
foreach ($command in @("python", "node", "npm", "ffmpeg", "ffprobe")) {
    $found = Get-Command $command -ErrorAction SilentlyContinue
    if ($found) { Write-Host "[OK]      $command -> $($found.Source)" -ForegroundColor Green }
    else { Write-Host "[MISSING] $command" -ForegroundColor Yellow }
}

Write-Host "`nAPI keys (.env)"
$envFile = Join-Path (Split-Path -Parent $PSScriptRoot) ".env"
foreach ($name in @("GEMINI_API_KEY", "OPENAI_API_KEY")) {
    $line = if (Test-Path $envFile) { Select-String -Path $envFile -Pattern "^$name=(.+)$" } else { $null }
    if ($line) { Write-Host "[OK]      $name is set" -ForegroundColor Green }
    else { Write-Host "[MISSING] $name is empty" -ForegroundColor Yellow }
}
