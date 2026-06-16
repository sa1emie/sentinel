#!/usr/bin/env bash
# Install the Sentinel launchd agent on macOS.
# Usage: ./scripts/install-launchd.sh
set -euo pipefail

SENTINEL_HOME="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TEMPLATE="$SENTINEL_HOME/scripts/com.sentinel.scheduler.plist"
DEST="$HOME/Library/LaunchAgents/com.sentinel.scheduler.plist"

if [[ ! -f "$TEMPLATE" ]]; then
    echo "template not found: $TEMPLATE" >&2
    exit 1
fi

mkdir -p "$HOME/Library/LaunchAgents"
sed "s|SENTINEL_HOME|$SENTINEL_HOME|g" "$TEMPLATE" > "$DEST"

launchctl unload "$DEST" 2>/dev/null || true
launchctl load "$DEST"
echo "installed: $DEST"
echo "logs: $SENTINEL_HOME/data/launchd.{out,err}.log"
echo "unload: launchctl unload $DEST"
