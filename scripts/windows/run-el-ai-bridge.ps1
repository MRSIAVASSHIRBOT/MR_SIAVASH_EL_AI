$ErrorActionPreference = "Stop"

$Root = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$Python = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
  throw "EL_AI virtual-environment Python was not found. Run the bridge setup instructions first."
}

$LogDirectory = Join-Path $env:LOCALAPPDATA "MR_SIAVASH_EL_AI\logs"
New-Item -ItemType Directory -Path $LogDirectory -Force | Out-Null
Get-ChildItem -LiteralPath $LogDirectory -Filter "bridge-*.log" -File -ErrorAction SilentlyContinue |
  Where-Object { $_.LastWriteTimeUtc -lt [DateTime]::UtcNow.AddDays(-14) } |
  Remove-Item -Force -ErrorAction SilentlyContinue

$Stamp = [DateTime]::UtcNow.ToString("yyyyMMdd-HHmmssfff")
$Stdout = Join-Path $LogDirectory "bridge-$Stamp-out.log"
$Stderr = Join-Path $LogDirectory "bridge-$Stamp-error.log"

$Process = Start-Process -FilePath $Python -ArgumentList @("-m", "el_ai") -WorkingDirectory $Root -NoNewWindow -Wait -PassThru -RedirectStandardOutput $Stdout -RedirectStandardError $Stderr
exit [int]$Process.ExitCode
