#!/usr/bin/env bash
# Safe cleanup helper for MarketMind AI.
# Default (--dry-run) prints exact commands without deleting anything.
# Pass --yes to actually execute local deletion. Pass --include-agent-logs to also remove the Antigravity session folder.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
AGENT_BRAIN_DIR="$HOME/.gemini/antigravity-cli/brain/58fc54ae-19fd-4cc4-9eaa-f247a2cee0e2"

CONFIRM=0
INCLUDE_AGENT_LOGS=0

for arg in "$@"; do
  case "$arg" in
    --yes) CONFIRM=1 ;;
    --dry-run) CONFIRM=0 ;;
    --include-agent-logs) INCLUDE_AGENT_LOGS=1 ;;
    *)
      echo "Unknown argument: $arg" >&2
      echo "Usage: $0 [--dry-run | --yes] [--include-agent-logs]" >&2
      exit 1
      ;;
  esac
done

CMDS=(
  "pkill -f \"uvicorn app.main:app\" || true"
  "pkill -f \"next\" || true"
  "rm -rf \"$HOME/Library/Caches/py-yfinance\" \"$HOME/Library/Caches/pip\" /tmp/mm_*"
  "cd \"$HOME\" && rm -rf \"$PROJECT_DIR\""
)

if [ "$INCLUDE_AGENT_LOGS" = "1" ]; then
  CMDS+=("rm -rf \"$AGENT_BRAIN_DIR\"")
fi

if [ "$CONFIRM" = "0" ]; then
  echo "DRY RUN — no files deleted. Commands that would run:"
  for c in "${CMDS[@]}"; do
    echo "  $c"
  done
  echo ""
  echo "To execute: (cd ~ && \"$PROJECT_DIR/scripts/delete_everything.sh\" --yes)"
  exit 0
fi

echo "Stopping running MarketMind servers (if any)..."
pkill -f "uvicorn app.main:app" || true
pkill -f "next" || true

echo "Removing any external host caches..."
rm -rf "$HOME/Library/Caches/py-yfinance" "$HOME/Library/Caches/pip" /tmp/mm_*

if [ "$INCLUDE_AGENT_LOGS" = "1" ] && [ -e "$AGENT_BRAIN_DIR" ]; then
  echo "Removing Antigravity session folder: $AGENT_BRAIN_DIR"
  rm -rf "$AGENT_BRAIN_DIR"
fi

echo "Removing project directory: $PROJECT_DIR"
cd "$HOME"
rm -rf "$PROJECT_DIR"
echo "Done. All MarketMind AI files deleted."
