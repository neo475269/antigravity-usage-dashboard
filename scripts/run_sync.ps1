$ErrorActionPreference = "Continue"
$RepoDir = "c:\Users\Administrator\Documents\Antigravity\antigravity-usage-dashboard"
$LogFile = Join-Path $RepoDir "scripts\sync.log"
$Python = "C:\Program Files\Python311\python.exe"
$Script = Join-Path $RepoDir "scripts\sync_usage.py"

$ts = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
$out = & $Python $Script --push 2>&1 | Out-String
$code = $LASTEXITCODE
if ($code -eq 0) {
    Add-Content -Path $LogFile -Value "[$ts] OK: $($out.Trim())"
} else {
    Add-Content -Path $LogFile -Value "[$ts] ERROR (exit $code): $($out.Trim())"
    exit $code
}
