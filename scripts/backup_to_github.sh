#!/usr/bin/env bash
# Usage: scripts/backup_to_github.sh <git-remote-url> ["commit message"]
# Initialises git if needed, commits everything not ignored, and pushes to a PRIVATE remote.
set -euo pipefail
REMOTE="${1:?usage: $0 <git-remote-url> [message]}"
MSG="${2:-backup $(date +%F_%H%M)}"
cd "$(dirname "$0")/.."
[ -d .git ] || git init -b main
git remote get-url origin >/dev/null 2>&1 && git remote set-url origin "$REMOTE" || git remote add origin "$REMOTE"
git add -A
if git diff --cached --quiet; then echo "nothing new to commit"; else git commit -m "$MSG"; fi
git push -u origin main
