#!/usr/bin/env bash
# Puts every file in packs/ into one release, which shows only once it is whole.
# Usage: release.sh TAG TITLE
set -euo pipefail

ls -l packs
# What a failed run left behind.
gh release delete "$1" --yes 2>/dev/null || true
gh release create "$1" packs/*.tar --draft --prerelease --target "$GITHUB_SHA" --title "$2" --notes \
  "Made from the FAA's public charts. Put the files in X-Plane 12/Custom Data/G3X Charts. Not for real navigation."
gh release edit "$1" --draft=false
