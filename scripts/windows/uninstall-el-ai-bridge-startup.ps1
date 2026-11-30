$ErrorActionPreference = "Stop"
$TaskName = "MR_SIAVASH_EL_AI_Bridge"
$Existing = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if ($null -eq $Existing) {
  Write-Host "No EL_AI bridge startup task is registered."
  exit 0
}
if ($Existing.State -eq "Running") {
  Stop-ScheduledTask -TaskName $TaskName
}
Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
Write-Host "EL_AI bridge startup task removed. The Cloudflare Telegram Worker and webhook were not changed."
