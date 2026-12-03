#!/bin/bash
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
# 启动: ./run_app.sh   停止: pkill -f "uvicorn app:app"   端口 8765
cd "$Whale_HL_PROBE" && nohup .venv/bin/uvicorn app:app --host 127.0.0.1 --port 8765 >> app.log 2>&1 &
