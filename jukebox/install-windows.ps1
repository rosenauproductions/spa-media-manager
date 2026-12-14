# Installs (or updates) the jukebox brain on a Windows PC, e.g. the Jellyfin server. No Docker needed.
# Open PowerShell as administrator (Start → type PowerShell → right-click → Run as administrator) and run:
#   irm https://raw.githubusercontent.com/rosenauproductions/spa-media-manager/jukebox/jukebox/install-windows.ps1 | iex
# Run the same line again any time to update; your settings and music choices are kept.

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'   # makes downloads much faster
$Branch = 'jukebox'
$Dir = Join-Path $env:ProgramData 'Jukebox'
$App = Join-Path $Dir 'app'
$Data = Join-Path $Dir 'data'
$Venv = Join-Path $Dir 'venv'
$Port = 8097
$Task = 'Jukebox Brain'

function Say($msg) { Write-Host "`n== $msg" -ForegroundColor Cyan }

$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $admin) { throw 'Please run PowerShell as administrator (right-click PowerShell → Run as administrator), then run the line again.' }

New-Item -ItemType Directory -Force -Path $Dir, $Data | Out-Null

# 1. Python 3.12 (a private copy for the jukebox is made from it)
Say 'Checking for Python 3.12'
$Py = Join-Path $env:ProgramFiles 'Python312\python.exe'
if (-not (Test-Path $Py)) {
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
        throw 'winget is missing. Install "App Installer" from the Microsoft Store, or Python 3.12 from python.org (tick "Install for all users"), then run this again.'
    }
    Say 'Installing Python 3.12 (a minute or two)'
    winget install -e --id Python.Python.3.12 --scope machine --silent --accept-package-agreements --accept-source-agreements | Out-Host
    if (-not (Test-Path $Py)) { throw "Python didn't install to $Py. Install Python 3.12 from python.org for all users, then run this again." }
}
& $Py --version

# 2. The jukebox code (the jukebox branch of the repository)
Say 'Downloading the jukebox'
$zip = Join-Path $env:TEMP 'jukebox.zip'
$tmp = Join-Path $env:TEMP 'jukebox-src'
Invoke-WebRequest "https://codeload.github.com/rosenauproductions/spa-media-manager/zip/refs/heads/$Branch" -OutFile $zip -UseBasicParsing
if (Test-Path $tmp) { Remove-Item $tmp -Recurse -Force }
Expand-Archive $zip $tmp -Force
$src = Get-ChildItem $tmp | Select-Object -First 1

# stop the running brain before replacing its files
if (Get-ScheduledTask -TaskName $Task -ErrorAction SilentlyContinue) { Stop-ScheduledTask -TaskName $Task -ErrorAction SilentlyContinue }
Get-CimInstance Win32_Process -Filter "Name = 'python.exe'" | Where-Object { $_.CommandLine -like '*-m jukebox*' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Start-Sleep -Seconds 1
if (Test-Path $App) { Remove-Item $App -Recurse -Force }
New-Item -ItemType Directory -Force -Path $App | Out-Null
foreach ($part in 'spa', 'jukebox') { Copy-Item (Join-Path $src.FullName $part) (Join-Path $App $part) -Recurse -Force }
Remove-Item (Join-Path $App 'jukebox\android') -Recurse -Force -ErrorAction SilentlyContinue   # the TV app's source isn't needed here

# 3. Its own Python environment
Say 'Installing what the jukebox needs (first time takes a few minutes)'
if (-not (Test-Path (Join-Path $Venv 'Scripts\python.exe'))) { & $Py -m venv $Venv }
$VPy = Join-Path $Venv 'Scripts\python.exe'
& $VPy -m pip install --upgrade pip --quiet --disable-pip-version-check
& $VPy -m pip install -r (Join-Path $App 'jukebox\requirements.txt') --quiet --disable-pip-version-check
if ($LASTEXITCODE -ne 0) { throw 'Installing the Python packages failed (see above).' }

# 3b. A browser of the jukebox's own for drawing the 3D on this PC's graphics card (Edge won't run
#     under the SYSTEM account the jukebox uses). About 150 MB, downloaded once, then kept current.
Say 'Getting the 3D browser (for "Draw the 3D on the media server")'
$env:PLAYWRIGHT_BROWSERS_PATH = Join-Path $Dir 'browsers'
& $VPy -m pip install playwright --quiet --disable-pip-version-check
& $VPy -m playwright install chromium
if ($LASTEXITCODE -ne 0) { Write-Host '  The 3D browser did not download; streaming will try Edge instead.' -ForegroundColor Yellow }

# 4. Start with Windows, restart if it stops
Say 'Setting it to start with Windows'
$run = Join-Path $Dir 'run.cmd'
@"
@echo off
set JUKEBOX_DATA=$Data
set SPA_DATA=$Data\spa
set JUKEBOX_PORT=$Port
cd /d "$App"
"$VPy" -m jukebox >> "$Data\brain.log" 2>&1
"@ | Set-Content -Path $run -Encoding ASCII
$action = New-ScheduledTaskAction -Execute 'cmd.exe' -Argument "/c `"$run`""
$trigger = New-ScheduledTaskTrigger -AtStartup
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable `
    -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero)
$principal = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest
Register-ScheduledTask -TaskName $Task -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force | Out-Null

# 5. Let phones and the TV reach it on the home network
Say "Opening port $Port in Windows Firewall"
Get-NetFirewallRule -DisplayName 'Jukebox brain' -ErrorAction SilentlyContinue | Remove-NetFirewallRule
New-NetFirewallRule -DisplayName 'Jukebox brain' -Direction Inbound -Protocol TCP -LocalPort $Port -Action Allow -Profile Any | Out-Null
# the 3D stream to the TV (Owner -> TV look -> "Draw the 3D on the media server") goes out through Edge or Chrome
Get-NetFirewallRule -DisplayName 'Jukebox 3D stream' -ErrorAction SilentlyContinue | Remove-NetFirewallRule
foreach ($b in @("${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe", "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe",
                 "$env:ProgramFiles\Google\Chrome\Application\chrome.exe") +
          @(Get-ChildItem (Join-Path $Dir 'browsers') -Recurse -Filter chrome.exe -ErrorAction SilentlyContinue | ForEach-Object FullName)) {
    if (Test-Path $b) { New-NetFirewallRule -DisplayName 'Jukebox 3D stream' -Direction Inbound -Program $b -Protocol UDP -Action Allow -Profile Any | Out-Null }
}

# 6. Start it and check
Say 'Starting the jukebox'
Start-ScheduledTask -TaskName $Task
$ok = $false
for ($i = 0; $i -lt 120 -and -not $ok; $i++) {   # the first start is slow (Python compiles everything once)
    Start-Sleep -Seconds 1
    try { Invoke-RestMethod "http://localhost:$Port/api/state" -TimeoutSec 2 | Out-Null; $ok = $true } catch { }
}
$ips = Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' -and $_.PrefixOrigin -ne 'WellKnown' } |
    Select-Object -ExpandProperty IPAddress
if ($ok) {
    Write-Host "`nThe jukebox is running." -ForegroundColor Green
    foreach ($ip in $ips) { Write-Host "  Phone (owner settings): http://${ip}:$Port" -ForegroundColor Yellow }
    foreach ($ip in $ips) { Write-Host "  Fire TV app address:    ${ip}:$Port   (Downloader: http://${ip}:$Port/apk)" -ForegroundColor Yellow }
    Write-Host "  Jellyfin address to type on the phone: http://<one of the addresses above>:8096"
    Write-Host "  Log: $Data\brain.log"
} else {
    Write-Host "`nIt didn't answer yet. Look at $Data\brain.log, or restart the PC and try http://localhost:$Port" -ForegroundColor Red
}
