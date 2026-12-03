#!/usr/bin/env bash
# 重建两个 venv（box 重启后 venv 可能丢失；10-29 11:15 发生过）。只在 venv 缺失/坏掉时动手；--force 强制重建。
# hl-unified: requirements.lock.txt；hl-probe: fastapi uvicorn requests websockets pillow numpy（playwright 只给截图脚本用，不装）。
set -u
UV=/usr/local/bin/uv; PYBASE=/usr/bin/python3; FORCE=${1:-}
ok_unified() { /workspace/hl-unified/.venv/bin/python -c "import websockets,numpy,pandas" >/dev/null 2>&1; }
ok_probe()   { /workspace/hl-probe/.venv/bin/python -c "import fastapi,uvicorn,requests,websockets,PIL,numpy" >/dev/null 2>&1; }
if [ "$FORCE" = --force ] || ! ok_unified; then
  echo "$(date '+%F %T') rebuild hl-unified/.venv"
  cd /workspace/hl-unified && rm -rf .venv && $UV venv --python $PYBASE .venv && $UV pip install --python .venv/bin/python -r requirements.lock.txt || { echo "hl-unified venv rebuild FAILED"; exit 1; }
fi
if [ "$FORCE" = --force ] || ! ok_probe; then
  echo "$(date '+%F %T') rebuild hl-probe/.venv"
  cd /workspace/hl-probe && rm -rf .venv && $UV venv --python $PYBASE .venv && $UV pip install --python .venv/bin/python fastapi uvicorn requests websockets pillow numpy || { echo "hl-probe venv rebuild FAILED"; exit 1; }
fi
ok_unified && ok_probe && echo "venvs ok"
