#!/usr/bin/env bash
# daily-cycle.sh — Read-only daily operations cycle for the Polymarket trader.
#
# Linux/macOS equivalent of scripts/daily-cycle.ps1 (Windows + PowerShell).
# Runs the safe, deterministic parts of the daily cycle in one shot:
#   health -> backup -> daily-run (read-only) -> sync -> settle -> reconcile -> notify
#
# Intended to be invoked by cron, systemd timer, or OpenClaw cron (see
# docs/scheduling.md). This wrapper NEVER submits, cancels, or approves real
# orders. Auto trading requires separately enabling [trading] mode = "auto" in
# config.toml and is not part of this cycle.
#
# Usage:
#   bash scripts/daily-cycle.sh
#   bash scripts/daily-cycle.sh --no-readonly   # allow remote reads in daily-run
#   bash scripts/daily-cycle.sh --keep-backups 30

set -euo pipefail

TRADER_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$TRADER_DIR"

READ_ONLY=true
KEEP_BACKUPS=14

while [[ $# -gt 0 ]]; do
  case "$1" in
    --no-readonly) READ_ONLY=false; shift ;;
    --keep-backups) KEEP_BACKUPS="$2"; shift 2 ;;
    --help|-h)
      echo "Usage: $0 [--no-readonly] [--keep-backups N]"
      echo ""
      echo "Options:"
      echo "  --no-readonly    Allow daily-run to perform remote reads (default: read-only)"
      echo "  --keep-backups N Number of database backups to retain (default: 14)"
      exit 0
      ;;
    *) echo "Unknown option: $1" >&2; exit 1 ;;
  esac
done

invoke_trader() {
  local description="$1"; shift
  echo "==> $description"
  local output
  if ! output=$(python trader.py "$@" 2>&1); then
    echo "$output"
    echo "!! step failed: $description"
    return 1
  fi
  echo "$output"
  return 0
}

# 1. Health gate: abort the whole cycle if the system is degraded.
if ! invoke_trader "health check" health; then
  echo "!! health degraded; aborting cycle before any sync/settle"
  python trader.py notify 2>&1 || true
  exit 3
fi

# Re-check output for degraded status.
HEALTH_OUTPUT=$(python trader.py health 2>&1)
if ! echo "$HEALTH_OUTPUT" | grep -qE "health:\s*(ok|warn)"; then
  echo "!! health degraded; aborting cycle"
  python trader.py notify 2>&1 || true
  exit 3
fi

# 2. Backup before any write-bearing step.
invoke_trader "database backup" db-backup --dir backups --keep "$KEEP_BACKUPS" >/dev/null

# 3. Advance the daily state machine (research/preflight) without remote writes.
DAILY_ARGS=("daily-run" "--hours" "48")
if $READ_ONLY; then
  DAILY_ARGS+=("--read-only")
fi
invoke_trader "daily-run (read-only)" "${DAILY_ARGS[@]}" >/dev/null

# 4. Reconcile remote state and settle resolved markets (read remote, write local).
invoke_trader "sync remote state" sync >/dev/null
invoke_trader "settle resolved markets" settle >/dev/null
invoke_trader "reconcile token cash ledger" reconcile >/dev/null

# 5. Push a digest of anything that happened.
invoke_trader "notify digest" notify >/dev/null

echo "==> daily cycle complete"
