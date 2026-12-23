#!/usr/bin/env bash
# Commit data and photos made by an Action and push. If the Studio saved meanwhile,
# start again from the latest version and redo the step (all steps are safe to repeat).
# Usage: scripts/commit.sh "message" "python -m erd draft"
set -euo pipefail
msg="$1"; redo="$2"
branch="${GITHUB_REF_NAME:-main}"
git config user.name "erd-bot"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
for attempt in 1 2 3; do
  git add -A data images
  if git diff --cached --quiet; then echo "Nothing to commit"; exit 0; fi
  git commit -q -m "$msg"
  if git push -q origin "HEAD:$branch"; then echo "Pushed: $msg"; exit 0; fi
  echo "Push refused (the file changed meanwhile); redoing on the latest version ($attempt/3)"
  git fetch -q origin "$branch"
  git reset -q --hard "origin/$branch"
  eval "$redo"
done
echo "Could not push after 3 tries" >&2
exit 1
