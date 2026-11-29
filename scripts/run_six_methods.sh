#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
method=${1:-all}
if [[ $# -gt 0 ]]; then shift; fi
case "$method" in
 csmith|yarpgen|fuzz4all|whitefox|featurefuzz|legofuzz|all|evaluate) ;;
 *) echo 'Usage: run_six_methods.sh {csmith|yarpgen|fuzz4all|whitefox|featurefuzz|legofuzz|all|evaluate} [options]' >&2; exit 2 ;;
esac
PYTHON=${PYTHON:-python3}
export PYTHONUNBUFFERED=1
if [[ -x .venv/bin/python ]]; then PYTHON=$PWD/.venv/bin/python; fi
if [[ $method == evaluate ]]; then
 exec "$PYTHON" scripts/evaluate_generated.py --study six-native-methods-v7-chat-c23-1000 --generators csmith yarpgen fuzz4all whitefox featurefuzz legofuzz "$@"
fi
if ! "$PYTHON" -c 'import openai,dotenv,pandas,yaml,tqdm,rich,requests,numpy' >/dev/null 2>&1; then
 "$PYTHON" -m pip install -r requirements.txt
fi
if [[ ! -x third_party/install/csmith/bin/csmith || ! -x third_party/yarpgen/build/yarpgen ]] || ! docker image inspect compiler-fuzzing:v1 >/dev/null 2>&1; then
 bash scripts/setup.sh
 if [[ -x .venv/bin/python ]]; then PYTHON=$PWD/.venv/bin/python; fi
fi
"$PYTHON" scripts/setup_methods.py
if [[ $method == legofuzz || $method == all ]]; then
 "$PYTHON" scripts/prepare_lego_native.py --config config/six-methods.yaml
fi
docker build -t compiler-fuzzing:c23-v2 -f docker/c23.Dockerfile .
docker build --build-arg BASE_IMAGE=compiler-fuzzing:c23-v2 -t compiler-fuzzing:metrics-c23-v2 -f docker/metrics.Dockerfile .
"$PYTHON" scripts/prepare_coverage.py --config config/six-methods.yaml
if [[ $method == whitefox || $method == all ]]; then
 "$PYTHON" scripts/prepare_whitefox_native.py --config config/six-methods.yaml
fi
if [[ $method == featurefuzz || $method == all ]]; then
 "$PYTHON" scripts/prepare_feature_native.py --config config/six-methods.yaml
fi
if [[ $method == all ]]; then
 exec "$PYTHON" scripts/run_experiment.py --generation-only --auto-evaluate --config config/six-methods.yaml --generators csmith yarpgen fuzz4all whitefox featurefuzz legofuzz "$@"
else
 exec "$PYTHON" scripts/run_experiment.py --generation-only --auto-evaluate --config config/six-methods.yaml --generators "$method" "$@"
fi
