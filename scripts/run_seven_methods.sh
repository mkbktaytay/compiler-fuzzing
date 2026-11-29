#!/usr/bin/env bash
# Compatibility entry point: now runs the six remaining methods.
set -euo pipefail
exec bash "$(dirname -- "${BASH_SOURCE[0]}")/run_six_methods.sh" "$@"
