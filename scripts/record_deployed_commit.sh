#!/usr/bin/env bash
# Write the current git HEAD to DEPLOYED_COMMIT after a verified deploy.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
if ! git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  echo "Not a git repository: $ROOT" >&2
  exit 1
fi
commit="$(git rev-parse HEAD)"
printf '%s\n' "$commit" >"$ROOT/DEPLOYED_COMMIT"
echo "DEPLOYED_COMMIT=$(cat "$ROOT/DEPLOYED_COMMIT")"