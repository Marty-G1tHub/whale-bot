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
# box 重启后一键恢复：检查/重建 venv -> hl-probe/start_all.sh（含 quant ctl.sh 进程）-> 看门狗。幂等，可重复跑。
set -u
T="$Whale_ROOT/tools"
mkdir -p "$Whale_RUN"
$T/rebuild_venvs.sh >> "$Whale_RUN/watchdog.log" 2>&1 || { echo "venv rebuild failed, see run/watchdog.log"; exit 1; }
"$Whale_HL_PROBE/start_all.sh"
sleep 3
"$Whale_RESEARCH/ctl.sh" start all   # 只记录研究进程 (已在跑则 REFUSE, 无害)
setsid nohup $T/watchdog.sh > /dev/null 2>&1 < /dev/null &
sleep 1; "$Whale_QUANT/ctl.sh" status all; "$Whale_RESEARCH/ctl.sh" status all; pgrep -af "tools/watchdog[.]sh"
