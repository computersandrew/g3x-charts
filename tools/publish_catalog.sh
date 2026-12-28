#!/usr/bin/env bash
# Adds the files in packs/ to catalog.tsv on the default branch.
# Usage: publish_catalog.sh TAG
set -euo pipefail

git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
for try in 1 2 3; do # the other job may do the same at this moment
  git fetch --quiet origin main
  git reset --quiet --hard origin/main
  python3 tools/catalog.py "$1" packs/*.tar
  git add catalog.tsv
  if git diff --cached --quiet; then exit 0; fi
  git commit --quiet -m "List the files of $1"
  if git push --quiet origin HEAD:main; then exit 0; fi
  sleep $((try * 5))
done
exit 1
