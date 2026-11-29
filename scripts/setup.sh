#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
ROOT=$PWD
PYTHON=${PYTHON:-python3}
if [[ ! -x .venv/bin/python ]]; then "$PYTHON" -m venv .venv; fi
.venv/bin/python -m pip install -r requirements.txt
command -v docker >/dev/null || { echo 'Install Docker Engine before continuing' >&2; exit 1; }
docker info >/dev/null
# Reuse only exact pinned sources. Never checkout/reset an existing user's repository.
mkdir -p third_party/install
for tool in csmith yarpgen; do
 if [[ $tool == csmith && -x third_party/install/csmith/bin/csmith ]]; then continue; fi
 if [[ $tool == yarpgen && -x third_party/yarpgen/build/yarpgen ]]; then continue; fi
 case "$tool" in
 csmith) repo=https://github.com/csmith-project/csmith.git; pin=0cdc710315cfee9035e22ef4363ca479270d1934 ;;
 yarpgen) repo=https://github.com/intel/yarpgen.git; pin=30072f7779b68a6efab72bc1f56b4f76a2706e03 ;;
 esac
 if [[ ! -d third_party/$tool/.git ]]; then
  git clone --no-checkout "$repo" "third_party/$tool"
  git -C "third_party/$tool" checkout --detach "$pin"
 fi
 [[ $(git -C "third_party/$tool" rev-parse HEAD) == "$pin" ]] || { echo "Pinned commit mismatch: $tool" >&2; exit 1; }
done
docker build -t compiler-fuzzing:v1 -f docker/Dockerfile .
# Tool build may access network; generated programs only run in the restricted runner.
if [[ ! -x third_party/install/csmith/bin/csmith ]]; then
 docker run --rm --user "$(id -u):$(id -g)" -v "$ROOT/third_party:/tools" compiler-fuzzing:v1 \
  sh -ec 'cmake -S /tools/csmith -B /tools/csmith/build -DCMAKE_INSTALL_PREFIX=/tools/install/csmith; cmake --build /tools/csmith/build -j2; cmake --install /tools/csmith/build'
fi
if [[ ! -x third_party/yarpgen/build/yarpgen ]]; then
 docker run --rm --user "$(id -u):$(id -g)" -v "$ROOT/third_party:/tools" compiler-fuzzing:v1 \
  sh -ec 'cmake -S /tools/yarpgen -B /tools/yarpgen/build; cmake --build /tools/yarpgen/build -j2'
fi
.venv/bin/python scripts/check_environment.py
printf 'Ready. Run: bash scripts/run_pilot.sh\n'
