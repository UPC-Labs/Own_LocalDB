# Starts Own_LocalDB: makes sure Ollama (the local AI) is running, opens the web app, then runs main.py.
# Double-click start.cmd instead of running this file if PowerShell blocks scripts.
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $here

$py = Join-Path $here ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) {
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if (-not $cmd) { Write-Host "Python was not found. Run install.ps1 first (see README.md)." -ForegroundColor Red; Read-Host "Press Enter to close"; return }
    $py = $cmd.Source
}

# Local AI: start Ollama if it is installed but not running (the AI features are optional).
function Test-Ollama { try { Invoke-RestMethod -Uri "http://127.0.0.1:11434/api/tags" -TimeoutSec 2 | Out-Null; return $true } catch { return $false } }
if (-not (Test-Ollama)) {
    $ollama = Get-Command ollama -ErrorAction SilentlyContinue
    $exe = $null
    if ($ollama) { $exe = $ollama.Source }
    elseif (Test-Path (Join-Path $env:LOCALAPPDATA "Programs\Ollama\ollama.exe")) { $exe = Join-Path $env:LOCALAPPDATA "Programs\Ollama\ollama.exe" }
    if ($exe) {
        Write-Host "Starting Ollama (local AI)..." -ForegroundColor DarkGray
        Start-Process -FilePath $exe -ArgumentList "serve" -WindowStyle Hidden
        for ($i = 0; $i -lt 15 -and -not (Test-Ollama); $i++) { Start-Sleep -Seconds 1 }
    } else {
        Write-Host "Ollama is not installed: the AI features are off. Everything else works. (See docs/00-install.md)" -ForegroundColor Yellow
    }
}

# Open the browser a few seconds after the server starts.
$port = if ($env:PORT) { $env:PORT } elseif ($env:XDB_PORT) { $env:XDB_PORT } else { "8000" }
Start-Process powershell -WindowStyle Hidden -ArgumentList "-NoProfile", "-Command", "Start-Sleep -Seconds 3; Start-Process 'http://127.0.0.1:$port/ui'"

& $py main.py
