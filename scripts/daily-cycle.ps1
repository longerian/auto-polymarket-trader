<#
.SYNOPSIS
  Read-only daily operations cycle for the Polymarket trader.

.DESCRIPTION
  LEGACY / ALTERNATE (Codex-era Windows wrapper, kept for history and for
  Windows deployments; current production scheduling is OpenClaw cron —
  see docs/scheduling.md "Three kinds of scheduling state").

  Runs the safe, deterministic parts of the daily cycle in one shot:
  health -> backup -> daily-run (read-only) -> sync -> settle -> reconcile -> notify.
  Intended to be invoked by Windows Task Scheduler (see docs/scheduling.md,
  "Legacy: registering a Windows Scheduled Task").

  This wrapper NEVER submits, cancels, or approves real orders. Auto trading
  requires separately enabling [trading] mode = "auto" in config.toml and is
  not part of this cycle. The cycle aborts before sync/settle if health is
  degraded, so an unknown order state or open blocker diagnostic halts the
  run instead of papering over it.

.PARAMETER TraderDir
  Repository root containing trader.py. Defaults to the script's parent dir.

.PARAMETER ReadOnly
  Pass -ReadOnly:$false to allow daily-run to perform remote reads it would
  otherwise skip. Default is $true (fully passive). Either way no orders are
  submitted.

.PARAMETER KeepBackups
  Number of timestamped database backups to retain. Default 14.

.EXAMPLE
  pwsh scripts/daily-cycle.ps1
#>

[CmdletBinding()]
param(
    [string]$TraderDir = (Split-Path -Parent $PSScriptRoot),
    [bool]$ReadOnly = $true,
    [int]$KeepBackups = 14
)

$ErrorActionPreference = "Stop"
Set-Location $TraderDir

function Invoke-Trader([string]$Description, [string[]]$Args) {
    Write-Host "==> $Description"
    $output = & python trader.py @Args 2>&1
    $code = $LASTEXITCODE
    $output | Write-Host
    if ($code -ne 0) {
        Write-Host "!! step failed (exit $code): $Description"
        return @{ Code = $code; Output = ($output -join "`n") }
    }
    return @{ Code = 0; Output = ($output -join "`n") }
}

# 1. Health gate: abort the whole cycle if the system is degraded.
$health = Invoke-Trader "health check" "health"
if ($health.Code -ne 0 -or ($health.Output -notmatch "health:\s*ok" -and $health.Output -notmatch "health:\s*warn")) {
    Write-Host "!! health degraded; aborting cycle before any sync/settle"
    & python trader.py notify 2>&1 | Write-Host
    exit 3
}

# 2. Backup before any write-bearing step.
Invoke-Trader "database backup" "db-backup", "--dir", "backups", "--keep", $KeepBackups | Out-Null

# 3. Advance the daily state machine (research/preflight) without remote writes.
$dailyArgs = @("daily-run", "--hours", "48")
if ($ReadOnly) { $dailyArgs += "--read-only" }
Invoke-Trader "daily-run (read-only)" $dailyArgs | Out-Null

# 4. Reconcile remote state and settle resolved markets (read remote, write local).
Invoke-Trader "sync remote state" "sync" | Out-Null
Invoke-Trader "settle resolved markets" "settle" | Out-Null
Invoke-Trader "reconcile token cash ledger" "reconcile" | Out-Null

# 5. Push a digest of anything that happened.
Invoke-Trader "notify digest" "notify" | Out-Null

Write-Host "==> daily cycle complete"
exit 0
