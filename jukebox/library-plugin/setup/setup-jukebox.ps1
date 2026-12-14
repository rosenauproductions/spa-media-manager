<#
  Installs or updates the 3D jukebox (the "brain" the TV app and phones talk to) on this Windows PC.
    - downloads the latest jukebox from GitHub and installs it in C:\ProgramData\Jukebox
    - runs it at boot as the "Jukebox Brain" task (Admin -> Plugins -> Jukebox: Start / Stop / Restart)
    - keeps it current: a nightly update at 4:45 ("Jukebox - Nightly update")
  Your jukebox settings and music choices are kept. Safe to run again: that is how you update by hand.
  Asks for admin rights itself. Run from the portal: Admin -> Plugins -> Jukebox -> Set up.
#>
param([switch]$Nightly)

$ErrorActionPreference = "Stop"
if (-not ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
  Start-Process powershell.exe -Verb RunAs -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`""
  exit
}
$Installer = "https://raw.githubusercontent.com/rosenauproductions/spa-media-manager/jukebox/jukebox/install-windows.ps1"
$Log = Join-Path $env:ProgramData "Jukebox\data\update.log"
New-Item -ItemType Directory -Path (Split-Path $Log) -Force | Out-Null

if ($Nightly) {
  # quiet run from the nightly task: only when online, and write what happened to the log
  try {
    Invoke-WebRequest "https://raw.githubusercontent.com" -UseBasicParsing -TimeoutSec 15 -Method Head | Out-Null
  } catch { Add-Content $Log "$(Get-Date -Format s) offline, skipped"; exit 0 }
  try {
    $code = (Invoke-WebRequest $Installer -UseBasicParsing -TimeoutSec 60).Content
    & ([scriptblock]::Create($code)) *>&1 | Out-File $Log -Append -Encoding utf8
    Add-Content $Log "$(Get-Date -Format s) nightly update done"
  } catch { Add-Content $Log "$(Get-Date -Format s) nightly update failed: $($_.Exception.Message)" }
  exit 0
}

Write-Host "Jukebox - install or update" -ForegroundColor Green
try {
  $code = (Invoke-WebRequest $Installer -UseBasicParsing -TimeoutSec 60).Content
  & ([scriptblock]::Create($code))
} catch {
  Write-Host "`nSetup failed: $($_.Exception.Message)" -ForegroundColor Red
  Read-Host "Press Enter to close" | Out-Null
  exit 1
}

Write-Host "`n== Nightly update" -ForegroundColor Cyan
$action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`" -Nightly"
$trigger = New-ScheduledTaskTrigger -Daily -At "04:45"
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 1)
$principal = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
Register-ScheduledTask -TaskName "Jukebox - Nightly update" -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force | Out-Null
Write-Host "  The jukebox updates itself every night at 4:45 (log: $Log)."

Write-Host "`n== Done" -ForegroundColor Cyan
Write-Host "  Manage it in the portal: Admin -> Plugins -> Jukebox (Start, Stop, Restart, Open)." -ForegroundColor Green
Read-Host "`nPress Enter to close" | Out-Null
