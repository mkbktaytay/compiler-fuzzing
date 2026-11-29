#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
PYTHON=${PYTHON:-python3}
if [[ -x .venv/bin/python ]]; then PYTHON=$PWD/.venv/bin/python; fi
exec "$PYTHON" scripts/run_experiment.py --mode time --seconds 1800 "$@"
