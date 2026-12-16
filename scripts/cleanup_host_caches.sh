#!/usr/bin/env bash
# Remove external host-SSD caches created outside the MarketMind AI project directory.

set -euo pipefail

TARGETS=(
  "$HOME/Library/Caches/py-yfinance"
  "$HOME/Library/Caches/pip"
)

for target in "${TARGETS[@]}"; do
  if [ -e "$target" ]; then
    SIZE="$(du -sh "$target" | awk '{print $1}')"
    rm -rf "$target"
    echo "Removed $target ($SIZE)"
  else
    echo "Already absent: $target"
  fi
done
