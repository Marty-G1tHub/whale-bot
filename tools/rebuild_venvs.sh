#!/usr/bin/env bash
# --- whale paths bootstrap: walk-up to lib/paths.sh; exit if not found ---
_WD="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
_whale_root=""
_d="$_WD"
for _ in 1 2 3 4 5 6; do
  if [ -f "$_d/lib/paths.sh" ]; then _whale_root="$_d"; break; fi
  _d="$(cd -- "$_d/.." && pwd)"
done
unset _WD _d
if [ -z "$_whale_root" ]; then echo "ERROR: cannot locate lib/paths.sh from ${BASH_SOURCE[0]}" >&2; exit 1; fi
source "$_whale_root/lib/paths.sh"
unset _whale_root
# --- end whale bootstrap ---
# 重建两个 venv（box 重启后 venv 可能丢失；10-29 11:15 发生过）。只在 venv 缺失/坏掉时动手；--force 强制重建。
# hl-unified: requirements.lock.txt；hl-probe: fastapi uvicorn requests websockets pillow numpy（playwright 只给截图脚本用，不装）。
set -u
UV=/usr/local/bin/uv; PYBASE=/usr/bin/python3; FORCE=${1:-}
ok_unified() { "$Whale_PY" -c "import websockets,numpy,pandas" >/dev/null 2>&1; }
ok_probe()   { "$Whale_PROBE_PY" -c "import fastapi,uvicorn,requests,websockets,PIL,numpy" >/dev/null 2>&1; }
if [ "$FORCE" = --force ] || ! ok_unified; then
  echo "$(date '+%F %T') rebuild hl-unified/.venv"
  cd "$Whale_ROOT" && rm -rf .venv && $UV venv --python $PYBASE .venv && $UV pip install --python .venv/bin/python -r requirements.lock.txt || { echo "hl-unified venv rebuild FAILED"; exit 1; }
fi
if [ "$FORCE" = --force ] || ! ok_probe; then
  echo "$(date '+%F %T') rebuild hl-probe/.venv"
  cd "$Whale_HL_PROBE" && rm -rf .venv && $UV venv --python $PYBASE .venv && $UV pip install --python .venv/bin/python fastapi uvicorn requests websockets pillow numpy || { echo "hl-probe venv rebuild FAILED"; exit 1; }
fi
ok_unified && ok_probe && echo "venvs ok"
