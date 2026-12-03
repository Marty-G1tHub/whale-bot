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
# 轻量看门狗：每 60s 检查核心常驻进程，挂了就按原命令行拉起，每次拉起写一行到 /workspace/whale-bot/run/watchdog.log。
# 防抖：同一进程 1 小时内最多拉起 3 次，超了只记日志不再拉（避免崩溃循环刷屏/刷 API）。
# venv 缺失时不拉起（先跑 tools/rebuild_venvs.sh 或 tools/boot.sh）。
# 启动：setsid nohup /workspace/whale-bot/tools/watchdog.sh >/dev/null 2>&1 < /dev/null &   停止：pkill -f whale-bot/tools/watchdog.sh
# 拉起 alerts.py 安全：启动先跑基线轮(只登记冷却不推送)；fusion_alerts 从 state 的 offset 续读，且 >600s 的行按 stale 丢弃。
set -u
LOG="$Whale_RUN/watchdog.log"
CTL="$Whale_QUANT/ctl.sh"
P="$Whale_HL_PROBE"
declare -A HIST
log() { echo "$(date '+%F %T') $*" >> $LOG; }
# name|pgrep 模式|启动命令（在 hl-probe 目录执行；与 start_all.sh 一致）
PROBE=(
 "collector|python collector.py|nohup .venv/bin/python collector.py >> collector.log 2>&1 < /dev/null &"
 "opt_collector|opt_collector.py|nohup .venv/bin/python opt_collector.py >> opt_collector.log 2>&1 < /dev/null &"
 "app|uvicorn app:app|./run_app.sh"
 "alerts|python alerts.py|nohup .venv/bin/python alerts.py >> alerts.log 2>&1 < /dev/null &"
 "hlmain|python hlmain.py|nohup .venv/bin/python hlmain.py >> hlmain.log 2>&1 < /dev/null &"
 "cexcol|python cexcol.py|nohup .venv/bin/python cexcol.py >> cexcol.log 2>&1 < /dev/null &"
 "wevents|python wevents.py|nohup .venv/bin/python wevents.py >> wevents.log 2>&1 < /dev/null &"
 "wapi|uvicorn wapi:app|nohup .venv/bin/python -m uvicorn wapi:app --host 0.0.0.0 --port 8766 >> wapi.log 2>&1 < /dev/null &"
 "wsnap|python wsnap.py|setsid nohup .venv/bin/python wsnap.py >> wsnap.log 2>&1 < /dev/null &"
 "wflow|python wflow.py|setsid nohup .venv/bin/python wflow.py >> wflow.log 2>&1 < /dev/null &"
 "fusion_alerts|python fusion_alerts.py|setsid nohup .venv/bin/python fusion_alerts.py --live >> fusion_alerts.log 2>&1 < /dev/null &"
)
RCTL="$Whale_RESEARCH/ctl.sh"
# research 只记录进程 (预注册 v1, 无推送): name:脚本
RESEARCH="volcard:rs_volcard.py delever:rs_delever.py gamma:rs_gamma.py markout:rs_markout.py"
QUANT="depth:depth_collector.py cascade:cascade.py event_study:event_study.py coinalyze:coinalyze_collector.py price_move:price_move_live.py"
allow() {  # 1 小时内拉起 <3 次才允许
  local n=$1 now; now=$(date +%s); local keep=""
  for t in ${HIST[$n]:-}; do [ $((now-t)) -lt 3600 ] && keep="$keep $t"; done
  HIST[$n]=$keep
  set -- $keep; [ $# -lt 3 ] || { log "SKIP $n: 已在 1h 内拉起 3 次，不再自动拉起（看日志排查）"; return 1; }
  HIST[$n]="$keep $now"
}
venv_ok() { [ -x $P/.venv/bin/python ] && [ -x "$Whale_PY" ]; }
exec 9>"$Whale_RUN/watchdog.lock"
flock -n 9 || { echo "watchdog already running"; exit 0; }   # 单实例; 子进程启动时关掉 fd 9, 不继承锁
log "watchdog start pid $$"
while true; do
  if ! venv_ok; then log "venv missing; 不拉起任何进程（跑 tools/rebuild_venvs.sh）"; sleep 60; continue; fi
  for e in "${PROBE[@]}"; do
    IFS='|' read -r n pat cmd <<< "$e"
    pgrep -f "$pat" >/dev/null && continue
    allow $n || continue
    (cd $P && eval "$cmd") 9>&- ; sleep 3
    np=$(pgrep -f "$pat" | tr '\n' ' ')
    log "RESTART $n (was dead) -> pid ${np:-FAILED}"
  done
  for q in $QUANT; do
    n=${q%%:*}; s=${q#*:}
    pgrep -f "python[0-9.]* .*$s( |$)" >/dev/null && continue
    allow $n || continue
    log "RESTART $n (was dead) -> $($CTL start $n 2>&1 9>&- | tr '\n' ' ')"
  done
  for q in $RESEARCH; do
    n=${q%%:*}; s=${q#*:}
    pgrep -f "python[0-9.]* .*$s( |$)" >/dev/null && continue
    [ -e "$Whale_RESEARCH/run/HOLD_$n" ] && continue   # 人工暂停: touch research/run/HOLD_<name>
    allow rs_$n || continue
    log "RESTART research $n (was dead) -> $($RCTL start $n 2>&1 9>&- | tr '\n' ' ')"
  done
  sleep 60
done
