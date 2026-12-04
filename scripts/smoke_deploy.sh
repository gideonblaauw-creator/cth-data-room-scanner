#!/usr/bin/env bash
# Post-deploy smoke: fixture scan + path-prefix unit tests (no live Drive).
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

echo "== Fixture dataroom scan (synthetic only) =="
python3 -m pytest tests/test_hitl_demo.py -v -k "fixture or manifest"

echo "== Application /dataroom prefix routes =="
python3 -m pytest tests/test_app_prefix.py -v

echo "== OK =="