<#
.SYNOPSIS
    Installs Vizier, the Civ 6 mentor for Claude, on Windows.

.DESCRIPTION
    Double-click "Install-Vizier.bat" in the Vizier folder, or run:
        powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install-windows.ps1

    What it does (it asks before anything that changes your system):
      1. Finds Python 3.12+ (offers to install it with winget if missing)
      2. Installs Vizier into %LOCALAPPDATA%\Vizier (no admin rights needed)
      3. Adds a `vizier` command to your user PATH (optional)
      4. Runs `vizier setup`: tuner setting, in-game alert panel, Claude Desktop
      5. Runs `vizier doctor` to check everything

    Run it again any time to update Vizier.

.PARAMETER Source
    What to install: a folder with pyproject.toml, a .whl or .zip file, or a
    URL. Default: this folder if run from a Vizier download, else the latest
    version from GitHub.

.PARAMETER Yes
    Answer yes to every question.
#>
param(
    [string]$Source = "",
    [switch]$Yes
)

$ErrorActionPreference = "Stop"
$env:PYTHONIOENCODING = "utf-8"   # so Vizier's output prints the same in every console
$GitHubZip = "https://github.com/lukasd181/the-chancellor/archive/refs/heads/main.zip"
$Root = Join-Path $env:LOCALAPPDATA "Vizier"
$Venv = Join-Path $Root "venv"
$VenvPython = Join-Path $Venv "Scripts\python.exe"
$VizierExe = Join-Path $Venv "Scripts\vizier.exe"

function Step([int]$n, [string]$text) {
    Write-Host ""
    Write-Host "[$n/5] $text" -ForegroundColor Cyan
}
function Ok([string]$text) { Write-Host "  OK  $text" -ForegroundColor Green }
function Warn([string]$text) { Write-Host "  !   $text" -ForegroundColor Yellow }
function Fail([string]$text) {
    Write-Host "  X   $text" -ForegroundColor Red
    Write-Host ""
    Write-Host "Setup stopped. See SETUP.md (Troubleshooting) or run this again after fixing the above."
    exit 1
}
function Ask([string]$question) {
    if ($Yes) { return $true }
    $answer = Read-Host "  $question [y/N]"
    return ($answer -match '^(y|yes)$')
}

# Returns the path of a Python 3.12+ interpreter, or $null.
function Find-Python {
    $candidates = @()
    foreach ($v in @("3.13", "3.12")) { $candidates += , @("py", "-$v") }
    foreach ($name in @("python", "python3")) { $candidates += , @($name) }
    foreach ($dir in @("Python313", "Python312")) {
        $candidates += , @((Join-Path $env:LOCALAPPDATA "Programs\Python\$dir\python.exe"))
    }
    foreach ($cmd in $candidates) {
        $exe = $cmd[0]
        $pyArgs = @()
        if ($cmd.Count -gt 1) { $pyArgs = $cmd[1..($cmd.Count - 1)] }
        if (-not (Get-Command $exe -ErrorAction SilentlyContinue) -and -not (Test-Path $exe)) { continue }
        try {
            # The Microsoft Store "python" placeholder prints a message and fails; real Pythons print a path.
            $out = & $exe @pyArgs -c "import sys; print(sys.executable if sys.version_info >= (3, 12) else '')" 2>$null
            if ($LASTEXITCODE -eq 0 -and $out -and (Test-Path $out.Trim())) { return $out.Trim() }
        } catch { }
    }
    return $null
}

Write-Host "Vizier installer for Windows" -ForegroundColor White
Write-Host "Vizier coaches your single-player Civ 6 games through Claude. It reads the game,"
Write-Host "never plays it, and only sees what you can see."

if ($env:WSL_DISTRO_NAME) {
    Fail "This is running inside WSL. Run it from Windows instead (double-click Install-Vizier.bat)."
}

# 1. Python ---------------------------------------------------------------------
Step 1 "Python 3.12 or newer"
$python = Find-Python
if (-not $python) {
    Warn "Python 3.12+ isn't installed."
    if ((Get-Command winget -ErrorAction SilentlyContinue) -and (Ask "Install Python 3.12 now with winget (for your user only)?")) {
        winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
        $python = Find-Python
    }
    if (-not $python) {
        Write-Host "  Install Python 3.12+ from https://www.python.org/downloads/windows/"
        Write-Host "  (tick 'Add python.exe to PATH'), then run this installer again."
        Fail "Python 3.12+ not found."
    }
}
Ok "Using $python"

# 2. Vizier ---------------------------------------------------------------------
Step 2 "Install Vizier into $Root"
if (-not $Source) {
    $Source = $GitHubZip
    if ($PSScriptRoot) {
        # Run from a Vizier download: install that copy
        $repo = Split-Path -Parent $PSScriptRoot
        if (Test-Path (Join-Path $repo "pyproject.toml")) { $Source = $repo }
    }
}
New-Item -ItemType Directory -Force -Path $Root | Out-Null
if (-not (Test-Path $VenvPython)) {
    & $python -m venv $Venv
    if ($LASTEXITCODE -ne 0) { Fail "Couldn't create the Python environment in $Venv." }
}
& $VenvPython -m pip install --quiet --disable-pip-version-check --upgrade pip
Write-Host "  Installing from $Source ..."
& $VenvPython -m pip install --quiet --disable-pip-version-check --upgrade "$Source"
if ($LASTEXITCODE -ne 0) { Fail "pip couldn't install Vizier from $Source (check your internet connection)." }
Ok "Vizier installed"

# 3. The `vizier` command ---------------------------------------------------------
Step 3 "The vizier command"
Set-Content -Path (Join-Path $Root "vizier.cmd") -Value "@`"%~dp0venv\Scripts\vizier.exe`" %*" -Encoding ASCII
$userPath = [Environment]::GetEnvironmentVariable("Path", "User")
if (-not $userPath) { $userPath = "" }
if (($userPath -split ";") -contains $Root) {
    Ok "vizier is on your PATH"
} elseif (Ask "Add the 'vizier' command to your PATH so it works in any terminal?") {
    $newPath = ($userPath.TrimEnd(";") + ";" + $Root).TrimStart(";")
    [Environment]::SetEnvironmentVariable("Path", $newPath, "User")
    Ok "Added. Open a new terminal to use 'vizier'."
} else {
    Warn "Skipped. You can always run: `"$Root\vizier.cmd`""
}

# 4. Game and Claude setup ----------------------------------------------------------
Step 4 "Game and Claude Desktop setup"
$setupArgs = @("setup", "--claude-desktop")
if ($Yes) { $setupArgs += "--yes" }
& $VizierExe @setupArgs

# 5. Check ----------------------------------------------------------------------
Step 5 "Check everything"
& $VizierExe doctor
$healthy = ($LASTEXITCODE -eq 0)

Write-Host ""
Write-Host "Next steps" -ForegroundColor White
Write-Host "  1. In Civ 6: Options -> Game -> 'Tuner (disables achievements)' -> On. Restart Civ 6."
Write-Host "  2. Load a single-player game (the main menu doesn't count)."
Write-Host "  3. Quit Claude Desktop fully (right-click its tray icon -> Quit) and open it again."
Write-Host "  4. In a new chat, click + -> vizier -> turn-check, or just ask: 'what should I do this turn?'"
if (-not $healthy) {
    Write-Host ""
    Write-Host "Some checks above failed. Fix those and run 'vizier doctor' again (it changes nothing)." -ForegroundColor Yellow
    Write-Host "A failed 'Game connection' is normal if Civ 6 isn't running with a game loaded yet."
}
