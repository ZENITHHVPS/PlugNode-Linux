# =====================================================================
# boot-timer.ps1 - Module 9 wall-clock boot time, run ON YOUR LAPTOP.
# Measures: power plugged in  ->  the Pi accepts SSH connections.
# Same method for PlugNode and Raspberry Pi OS Lite, so it's fair.
#
# Usage (PowerShell, in the folder with this file):
#   powershell -ExecutionPolicy Bypass -File .\boot-timer.ps1 -Target 192.168.x.x -Label PlugNode
#   powershell -ExecutionPolicy Bypass -File .\boot-timer.ps1 -Target 192.168.x.x -Label PiOSLite
# Use the Pi's IP address (not a .local name) for both systems, so a
# slow name lookup doesn't get counted as boot time.
# =====================================================================
param(
  [Parameter(Mandatory = $true)][string]$Target,
  [string]$Label = "PlugNode",
  [int]$Port = 22,
  [int]$TimeoutSec = 300
)

Write-Host ""
Write-Host "Boot timer for $Label ($Target, port $Port)"
Write-Host "1. The Pi must be OFF (unplugged) and your laptop on the hotspot."
Read-Host  "2. Press Enter at the exact moment you plug in the Pi's power"

$sw = [System.Diagnostics.Stopwatch]::StartNew()
$ready = $false
while ($sw.Elapsed.TotalSeconds -lt $TimeoutSec) {
  $client = New-Object System.Net.Sockets.TcpClient
  try {
    $task = $client.ConnectAsync($Target, $Port)
    if ($task.Wait(1000) -and $client.Connected) { $ready = $true }
  } catch { }
  finally { $client.Close() }
  if ($ready) { break }
  Write-Host -NoNewline ("`r   waiting... {0,6:N1} s" -f $sw.Elapsed.TotalSeconds)
  Start-Sleep -Milliseconds 500
}
$sw.Stop()
$secs = [math]::Round($sw.Elapsed.TotalSeconds, 1)
Write-Host ""

if (-not $ready) {
  Write-Host "No SSH answer after $TimeoutSec s. Check the IP, the hotspot, and that the Pi booted." -ForegroundColor Red
  exit 1
}

Write-Host "$Label accepted SSH after $secs s (power -> SSH ready)" -ForegroundColor Green
$csv = Join-Path ([Environment]::GetFolderPath("Desktop")) "boot-times.csv"
if (-not (Test-Path $csv)) { "date,label,target,seconds" | Out-File -FilePath $csv -Encoding ascii }
"{0},{1},{2},{3}" -f (Get-Date -Format "yyyy-MM-dd HH:mm"), $Label, $Target, $secs | Out-File -FilePath $csv -Append -Encoding ascii
Write-Host "Added to $csv  (do 3 runs per system and average them)"
