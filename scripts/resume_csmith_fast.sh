#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
PYTHON=${PYTHON:-python3}
if [[ -x .venv/bin/python ]]; then PYTHON=$PWD/.venv/bin/python; fi
exec "$PYTHON" scripts/resume_measurements_parallel.py --run results/runs/20261127T154200-6ba3ff5e --workers 2 "$@"
