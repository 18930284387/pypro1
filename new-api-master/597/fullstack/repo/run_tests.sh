#!/usr/bin/env sh
set -eu

SCRIPT_DIR="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
cd "$SCRIPT_DIR"
export PYTHONPATH="$SCRIPT_DIR"
export PYTHONDONTWRITEBYTECODE=1
mkdir -p test-reports

echo "[tests] integration"
python -m pytest -m "not e2e" --junitxml "test-reports/integration.xml"

echo "[tests] e2e"
python -m pytest -m e2e --junitxml "test-reports/e2e.xml"
