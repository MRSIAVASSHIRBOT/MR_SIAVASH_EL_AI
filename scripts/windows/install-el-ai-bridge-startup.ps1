$ErrorActionPreference = "Stop"

$Root = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$Python = Join-Path $Root ".venv\Scripts\python.exe"
$EnvPath = Join-Path $Root ".env"
$Runner = Join-Path $PSScriptRoot "run-el-ai-bridge.ps1"

foreach ($Path in @($Python, $EnvPath, $Runner)) {
  if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
    throw "Required EL_AI file is missing: $Path"
  }
}

$Values = @{}
foreach ($Line in (Get-Content -LiteralPath $EnvPath)) {
  if ($Line -match '^\s*([A-Z0-9_]+)\s*=\s*(.*?)\s*$') {
    $Value = $Matches[2].Trim()
    if (($Value.StartsWith('"') -and $Value.EndsWith('"')) -or ($Value.StartsWith("'") -and $Value.EndsWith("'"))) {
      $Value = $Value.Substring(1, $Value.Length - 2)
    }
    $Values[$Matches[1]] = $Value
  }
}

if ($Values["TELEGRAM_TRANSPORT"] -ne "cloudflare_bridge") {
  throw "TELEGRAM_TRANSPORT must be cloudflare_bridge."
}
if ($Values["LOCAL_AGENT_CONTROL_ENABLED"] -ne "true") {
  throw "LOCAL_AGENT_CONTROL_ENABLED must be true."
}
if ($Values["TELEGRAM_BRIDGE_URL"] -notmatch '^https://[^/\s]+/?$') {
  throw "TELEGRAM_BRIDGE_URL must be the Worker HTTPS origin without a webhook path."
}
if ($Values["TELEGRAM_BRIDGE_SHARED_SECRET"].Length -lt 32) {
  throw "TELEGRAM_BRIDGE_SHARED_SECRET is missing or shorter than the supported minimum."
}
if ($Values["TELEGRAM_OWNER_IDS"] -notmatch '^\d+(\s*,\s*\d+)*$') {
  throw "TELEGRAM_OWNER_IDS must contain the configured numeric owner ID."
}
if ([string]::IsNullOrWhiteSpace($Values["EL_AGENT_API_BASE_URL"])) {
  $Values["EL_AGENT_API_BASE_URL"] = "http://127.0.0.1:8765"
}
if ($Values["EL_AGENT_API_BASE_URL"] -notmatch '^http://(127\.0\.0\.1|localhost|\[::1\])(:\d+)?/?$') {
  throw "EL_AGENT_API_BASE_URL must use HTTP loopback only."
}

$Health = $null
try {
  $Health = Invoke-RestMethod -Uri "http://127.0.0.1:8765/health" -TimeoutSec 3
} catch {
  throw "EL_AGENT is not responding on its loopback health endpoint. Start it before installing the EL_AI bridge task."
}
if ($Health.status -ne "ok" -or $Health.service -ne "MR_SIAVASH_EL_AGENT") {
  throw "The loopback service on port 8765 did not identify itself as MR_SIAVASH_EL_AGENT."
}

$TokenStatus = & $Python -m el_ai agent-token status
if ($LASTEXITCODE -ne 0 -or ($TokenStatus -notmatch '^EL_AGENT token: configured
$TaskName = "MR_SIAVASH_EL_AI_Bridge"
$Identity = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$PowerShell = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
$Arguments = '-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File "' + $Runner + '"'
$Action = New-ScheduledTaskAction -Execute $PowerShell -Argument $Arguments -WorkingDirectory $Root
$Trigger = New-ScheduledTaskTrigger -AtLogOn -User $Identity
$Principal = New-ScheduledTaskPrincipal -UserId $Identity -LogonType Interactive -RunLevel Limited
$Settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero)

Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Principal $Principal -Settings $Settings -Description "Starts the outbound-only, signed-queue EL_AI consumer for the local Windows Agent." -Force | Out-Null
Start-ScheduledTask -TaskName $TaskName
Write-Host "EL_AI bridge task installed and started for the current Windows user."
Write-Host "The task runs without administrator elevation and retries a non-zero exit every minute."
Write-Host "Telegram remains on the Cloudflare Worker if this local task or Windows is unavailable."
Write-Host "Inspect with: Get-ScheduledTaskInfo -TaskName $TaskName"
)) {
  throw "EL_AGENT API token is not available in the current Windows credential vault."
}

$TaskName = "MR_SIAVASH_EL_AI_Bridge"
$Identity = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$PowerShell = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
$Arguments = '-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File "' + $Runner + '"'
$Action = New-ScheduledTaskAction -Execute $PowerShell -Argument $Arguments -WorkingDirectory $Root
$Trigger = New-ScheduledTaskTrigger -AtLogOn -User $Identity
$Principal = New-ScheduledTaskPrincipal -UserId $Identity -LogonType Interactive -RunLevel Limited
$Settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero)

Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Principal $Principal -Settings $Settings -Description "Starts the outbound-only, signed-queue EL_AI consumer for the local Windows Agent." -Force | Out-Null
Start-ScheduledTask -TaskName $TaskName
Write-Host "EL_AI bridge task installed and started for the current Windows user."
Write-Host "The task runs without administrator elevation and retries a non-zero exit every minute."
Write-Host "Telegram remains on the Cloudflare Worker if this local task or Windows is unavailable."
Write-Host "Inspect with: Get-ScheduledTaskInfo -TaskName $TaskName"
