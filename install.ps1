<#
  Own_LocalDB installer for Windows (PowerShell 5.1 or newer).

  One line (replace YOUR_GITHUB_USER with the account that hosts your copy of the project):
      irm https://raw.githubusercontent.com/YOUR_GITHUB_USER/Own_LocalDB/main/install.ps1 | iex

  It does this, and tells you before each step:
    1. finds Python 3.11 or newer (installs Python 3.12 with winget if missing)
    2. downloads the project and puts it in  %USERPROFILE%\Own_LocalDB  (an update keeps your data)
    3. creates a private Python environment (.venv) and installs the requirements
    4. installs Ollama (the free local AI) and downloads two small models: llama3.2:3b and nomic-embed-text
    5. adds a "Own_LocalDB" shortcut to your Desktop that starts everything

  Nothing is changed outside the install folder, Python, Ollama and the Desktop shortcut. No administrator rights are needed.

  Options (when you download the file and run it:  .\install.ps1 -SkipModels)
  Options when using the one-liner: set an environment variable to 1 first, for example
      $env:XDB_SKIP_MODELS = "1"; irm <url> | iex

      -InstallDir   / XDB_INSTALL_DIR    where to install              (default: %USERPROFILE%\Own_LocalDB)
      -ZipUrl       / XDB_ZIP_URL        where to download the project (default: your GitHub repository, main branch)
      -ZipSha256    / XDB_ZIP_SHA256     optional checksum the download must match
      -FromZip      / XDB_FROM_ZIP       use a zip file already on this computer (works offline)
      -SkipOllama   / XDB_SKIP_OLLAMA    do not install Ollama
      -SkipModels   / XDB_SKIP_MODELS    install Ollama but do not download the AI models
      -NoShortcut   / XDB_NO_SHORTCUT    no Desktop shortcut
      -RunTests     / XDB_RUN_TESTS      run the test suite at the end (about 2 minutes)
      -Start        / XDB_START          start Own_LocalDB when the install finishes
#>
param(
    [string]$InstallDir = $(if ($env:XDB_INSTALL_DIR) { $env:XDB_INSTALL_DIR } else { Join-Path $HOME "Own_LocalDB" }),
    [string]$ZipUrl = $(if ($env:XDB_ZIP_URL) { $env:XDB_ZIP_URL } else { "https://github.com/YOUR_GITHUB_USER/Own_LocalDB/archive/refs/heads/main.zip" }),
    [string]$ZipSha256 = $env:XDB_ZIP_SHA256,
    [string]$FromZip = $env:XDB_FROM_ZIP,
    [string]$ChatModel = "llama3.2:3b",
    [string]$EmbedModel = "nomic-embed-text",
    [switch]$SkipOllama = ($env:XDB_SKIP_OLLAMA -eq "1"),
    [switch]$SkipModels = ($env:XDB_SKIP_MODELS -eq "1"),
    [switch]$NoShortcut = ($env:XDB_NO_SHORTCUT -eq "1"),
    [switch]$RunTests = ($env:XDB_RUN_TESTS -eq "1"),
    [switch]$Start = ($env:XDB_START -eq "1")
)

# Everything lives inside a function so that "return" never closes the window of someone who used  irm | iex.
function Install-OwnLocalDB {
    param($InstallDir, $ZipUrl, $ZipSha256, $FromZip, $ChatModel, $EmbedModel, $SkipOllama, $SkipModels, $NoShortcut, $RunTests, $Start)

    $ErrorActionPreference = "Continue"   # native programs write warnings to stderr; we check exit codes ourselves
    $ProgressPreference = "SilentlyContinue"      # makes downloads much faster in Windows PowerShell
    try { [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 } catch { }

    function Say($text)  { Write-Host ""; Write-Host "==> $text" -ForegroundColor Cyan }
    function Ok($text)   { Write-Host "    $text" -ForegroundColor Green }
    function Note($text) { Write-Host "    $text" -ForegroundColor Yellow }
    function Refresh-Path {
        $machine = [Environment]::GetEnvironmentVariable("Path", "Machine")
        $user = [Environment]::GetEnvironmentVariable("Path", "User")
        $env:Path = (@($machine, $user) | Where-Object { $_ }) -join ";"
    }
    function Test-PythonExe($exe, $prefixArgs) {
        # True and the path when this is a real Python 3.11+ (not the Microsoft Store placeholder).
        try {
            $out = & $exe @prefixArgs -c "import sys; print('%d.%d' % sys.version_info[:2]); print(sys.executable)" 2>$null
            if ($LASTEXITCODE -ne 0 -or -not $out) { return $null }
            $lines = @($out)
            if ($lines.Count -lt 2) { return $null }
            $v = [version]$lines[0]
            if ($v -ge [version]"3.11") { return $lines[1] }
        } catch { }
        return $null
    }
    function Find-Python {
        $candidates = @(
            @{ Exe = "py";      Pre = @("-3.12") }, @{ Exe = "py"; Pre = @("-3.13") }, @{ Exe = "py"; Pre = @("-3.11") },
            @{ Exe = "python";  Pre = @() },        @{ Exe = "python3"; Pre = @() })
        foreach ($c in $candidates) {
            if (Get-Command $c.Exe -ErrorAction SilentlyContinue) {
                $found = Test-PythonExe $c.Exe $c.Pre
                if ($found) { return $found }
            }
        }
        foreach ($v in @("312", "313", "311")) {
            $p = Join-Path $env:LOCALAPPDATA "Programs\Python\Python$v\python.exe"
            if (Test-Path $p) { $found = Test-PythonExe $p @(); if ($found) { return $found } }
        }
        return $null
    }
    function Find-Ollama {
        $cmd = Get-Command ollama -ErrorAction SilentlyContinue
        if ($cmd) { return $cmd.Source }
        foreach ($p in @((Join-Path $env:LOCALAPPDATA "Programs\Ollama\ollama.exe"), "C:\Program Files\Ollama\ollama.exe")) {
            if (Test-Path $p) { return $p }
        }
        return $null
    }
    function Test-OllamaServer {
        try { Invoke-RestMethod -Uri "http://127.0.0.1:11434/api/tags" -TimeoutSec 3 | Out-Null; return $true } catch { return $false }
    }

    Write-Host ""
    Write-Host "Own_LocalDB installer" -ForegroundColor White
    Write-Host "A private database with a built-in workbench and a local AI." -ForegroundColor DarkGray

    if ($env:OS -ne "Windows_NT") {
        Write-Host "This installer is for Windows. On Linux or macOS follow docs/00-install.md (manual steps)." -ForegroundColor Red
        return
    }

    # ---------------------------------------------------------------- 1. Python
    Say "Step 1 of 5: Python"
    $python = Find-Python
    if (-not $python) {
        Note "Python 3.11 or newer was not found."
        if (Get-Command winget -ErrorAction SilentlyContinue) {
            Note "Installing Python 3.12 with winget (for your user only)..."
            winget install -e --id Python.Python.3.12 --scope user --silent --accept-package-agreements --accept-source-agreements | Out-Host
            Refresh-Path
            $python = Find-Python
        }
        if (-not $python) {
            Write-Host "Could not install Python automatically." -ForegroundColor Red
            Write-Host "Install Python 3.12 from https://www.python.org/downloads/ (tick 'Add python.exe to PATH'), then run this installer again." -ForegroundColor Red
            return
        }
    }
    Ok "Python found: $python"

    # ---------------------------------------------------------------- 2. Project files
    Say "Step 2 of 5: project files -> $InstallDir"
    $work = Join-Path ([IO.Path]::GetTempPath()) ("xdb_install_" + [Guid]::NewGuid().ToString("N").Substring(0, 8))
    New-Item -ItemType Directory -Path $work -ErrorAction Stop | Out-Null
    try {
        $zip = Join-Path $work "project.zip"
        if ($FromZip) {
            if (-not (Test-Path $FromZip)) { Write-Host "Zip file not found: $FromZip" -ForegroundColor Red; return }
            Copy-Item $FromZip $zip -ErrorAction Stop
            Ok "Using local file $FromZip"
        } else {
            if ($ZipUrl -match "YOUR_GITHUB_USER") {
                Write-Host "This copy of the installer still has the placeholder YOUR_GITHUB_USER in it." -ForegroundColor Red
                Write-Host "Either edit the one-line command with your GitHub user name, or point it at a zip:" -ForegroundColor Red
                Write-Host '    $env:XDB_ZIP_URL = "https://.../Own_LocalDB.zip"; irm <installer url> | iex' -ForegroundColor Red
                Write-Host '    .\install.ps1 -FromZip C:\path\Own_LocalDB.zip' -ForegroundColor Red
                return
            }
            Note "Downloading $ZipUrl"
            Invoke-WebRequest -Uri $ZipUrl -OutFile $zip -UseBasicParsing -ErrorAction Stop
        }
        if ($ZipSha256) {
            $actual = (Get-FileHash $zip -Algorithm SHA256 -ErrorAction Stop).Hash
            if ($actual -ne $ZipSha256.Trim().ToUpper()) {
                Write-Host "The download does not match the expected checksum. Nothing was installed." -ForegroundColor Red
                Write-Host "  expected: $($ZipSha256.Trim().ToUpper())" -ForegroundColor Red
                Write-Host "  got:      $actual" -ForegroundColor Red
                return
            }
            Ok "Checksum matches."
        }
        $extract = Join-Path $work "x"
        Expand-Archive -Path $zip -DestinationPath $extract -Force -ErrorAction Stop
        $root = $null
        if (Test-Path (Join-Path $extract "main.py")) { $root = $extract }
        else { $root = Get-ChildItem $extract -Directory | Where-Object { Test-Path (Join-Path $_.FullName "main.py") } | Select-Object -First 1 | ForEach-Object { $_.FullName } }
        if (-not $root) { Write-Host "This zip does not look like Own_LocalDB (no main.py inside)." -ForegroundColor Red; return }

        $updating = Test-Path (Join-Path $InstallDir "main.py")
        if (-not (Test-Path $InstallDir)) { New-Item -ItemType Directory -Path $InstallDir | Out-Null }
        # Copy the code. Your databases, accounts, secret key, exports and virtual environment are never touched.
        $null = robocopy $root $InstallDir /E /XD data Downloads .venv __pycache__ .pytest_cache node_modules /XF users.db .xdb_secret /NFL /NDL /NJH /NJS /NP
        if ($LASTEXITCODE -ge 8) { Write-Host "Copying files failed (robocopy code $LASTEXITCODE)." -ForegroundColor Red; return }
        $global:LASTEXITCODE = 0
        New-Item -ItemType Directory -Force -Path (Join-Path $InstallDir "Downloads") | Out-Null
        if ($updating) { Ok "Updated the code. Your databases, accounts and exports were kept." } else { Ok "Installed." }
    } finally {
        Remove-Item -Recurse -Force $work -ErrorAction SilentlyContinue
    }

    # ---------------------------------------------------------------- 3. Python environment
    Say "Step 3 of 5: Python packages (private .venv inside the install folder)"
    $venvPy = Join-Path $InstallDir ".venv\Scripts\python.exe"
    if (-not (Test-Path $venvPy)) { & $python -m venv (Join-Path $InstallDir ".venv"); if ($LASTEXITCODE -ne 0) { Write-Host "Could not create the Python environment." -ForegroundColor Red; return } }
    & $venvPy -m pip install --upgrade pip --quiet --disable-pip-version-check
    & $venvPy -m pip install -r (Join-Path $InstallDir "requirements.txt") --quiet --disable-pip-version-check
    if ($LASTEXITCODE -ne 0) { Write-Host "Installing the Python packages failed. Check your internet connection and run the installer again." -ForegroundColor Red; return }
    & $venvPy -c "import xdb, fastapi, uvicorn; print('ok')" | Out-Null
    if ($LASTEXITCODE -ne 0) { Write-Host "The project did not import correctly." -ForegroundColor Red; return }
    Ok "Packages installed."

    # ---------------------------------------------------------------- 4. Ollama + models
    Say "Step 4 of 5: Ollama (the local AI)"
    $ollamaReady = $false
    if ($SkipOllama) {
        Note "Skipped (-SkipOllama). The AI features will say the AI is not available; everything else works."
    } else {
        $ollama = Find-Ollama
        if (-not $ollama) {
            Note "Ollama is not installed. Installing it now..."
            $installed = $false
            if (Get-Command winget -ErrorAction SilentlyContinue) {
                winget install -e --id Ollama.Ollama --silent --accept-package-agreements --accept-source-agreements | Out-Host
                Refresh-Path; $ollama = Find-Ollama; if ($ollama) { $installed = $true }
            }
            if (-not $installed) {
                $setup = Join-Path ([IO.Path]::GetTempPath()) "OllamaSetup.exe"
                Note "Downloading the Ollama installer from ollama.com ..."
                Invoke-WebRequest -Uri "https://ollama.com/download/OllamaSetup.exe" -OutFile $setup -UseBasicParsing -ErrorAction Stop
                Start-Process -FilePath $setup -ArgumentList "/SILENT" -Wait
                Remove-Item $setup -Force -ErrorAction SilentlyContinue
                Refresh-Path; $ollama = Find-Ollama
            }
        }
        if (-not $ollama) {
            Note "Ollama could not be installed automatically. Install it from https://ollama.com/download and run this installer again."
        } else {
            Ok "Ollama found: $ollama"
            if (-not (Test-OllamaServer)) {
                Note "Starting the Ollama service..."
                Start-Process -FilePath $ollama -ArgumentList "serve" -WindowStyle Hidden
                for ($i = 0; $i -lt 30 -and -not (Test-OllamaServer); $i++) { Start-Sleep -Seconds 1 }
            }
            if (-not (Test-OllamaServer)) {
                Note "The Ollama service did not start. Open the Ollama app once, then run this installer again."
            } else {
                $ollamaReady = $true
                if ($SkipModels) {
                    Note "Models skipped (-SkipModels). Later run:  ollama pull $ChatModel   and   ollama pull $EmbedModel"
                } else {
                    $have = (& $ollama list 2>$null | Out-String)
                    foreach ($m in @($ChatModel, $EmbedModel)) {
                        $short = $m.Split(":")[0]
                        if ($have -match [regex]::Escape($short)) { Ok "Model $m is already downloaded."; continue }
                        Note "Downloading model $m (this is a one-time download; $ChatModel is about 2 GB)..."
                        & $ollama pull $m
                        if ($LASTEXITCODE -ne 0) { Note "Could not download $m. Run  ollama pull $m  later." } else { Ok "Model $m ready." }
                    }
                }
            }
        }
    }

    # ---------------------------------------------------------------- 5. Shortcut
    Say "Step 5 of 5: start menu"
    $startCmd = Join-Path $InstallDir "start.cmd"
    if (-not $NoShortcut -and (Test-Path $startCmd)) {
        try {
            $desktop = [Environment]::GetFolderPath("Desktop")
            $shell = New-Object -ComObject WScript.Shell
            $lnk = $shell.CreateShortcut((Join-Path $desktop "Own_LocalDB.lnk"))
            $lnk.TargetPath = $startCmd
            $lnk.WorkingDirectory = $InstallDir
            $lnk.Description = "Start Own_LocalDB (database + web app + local AI)"
            $lnk.Save()
            Ok "Desktop shortcut created: Own_LocalDB"
        } catch { Note "Could not create the shortcut ($($_.Exception.Message)). You can still double-click start.cmd in $InstallDir." }
    } else { Note "No shortcut. Start it by double-clicking start.cmd in $InstallDir." }

    if ($RunTests) {
        Say "Running the test suite (about 2 minutes)"
        Push-Location $InstallDir
        try { & $venvPy -m pytest -q } finally { Pop-Location }
    }

    Write-Host ""
    Write-Host "Done." -ForegroundColor Green
    Write-Host "  Start it:     double-click the Own_LocalDB shortcut, or run  $startCmd"
    Write-Host "  Then open:    http://127.0.0.1:8000/ui     (first time: Create account, the first account becomes the admin)"
    Write-Host "  Install folder: $InstallDir"
    if (-not $ollamaReady -and -not $SkipOllama) { Write-Host "  AI note:      Ollama is not ready yet. See docs/00-install.md, section 'AI does not answer'." -ForegroundColor Yellow }

    if ($Start -and (Test-Path $startCmd)) {
        Write-Host ""
        Write-Host "Starting Own_LocalDB..." -ForegroundColor Cyan
        Start-Process -FilePath $startCmd -WorkingDirectory $InstallDir
    }
}

try {
    Install-OwnLocalDB -InstallDir $InstallDir -ZipUrl $ZipUrl -ZipSha256 $ZipSha256 -FromZip $FromZip -ChatModel $ChatModel -EmbedModel $EmbedModel `
        -SkipOllama ([bool]$SkipOllama) -SkipModels ([bool]$SkipModels) -NoShortcut ([bool]$NoShortcut) -RunTests ([bool]$RunTests) -Start ([bool]$Start)
} catch {
    Write-Host ""
    Write-Host "The install stopped: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host "Nothing is half-installed that a second run cannot fix. Run the same command again, or see docs/00-install.md." -ForegroundColor Red
}
