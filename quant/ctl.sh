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
# Quant 常驻进程控制（Whale Bot 10-29 迁移时加入）。无守护、无 cron：进程挂了不会自动拉起。
# 用法：./ctl.sh start|stop|restart|status <depth|cascade|event_study|coinalyze|price_move|all>
# - start 前若同名脚本已在运行（任意目录，包括旧 /workspace/quant-bot），拒绝启动：
#   coinalyze 共用一个 key 额度、depth 共用 HL IP 限流，绝不能同时跑两个。
# - 启动方式：setsid nohup + 新 venv，清掉所有 FUSION_* 环境变量，stdout/stderr 追加到 run/<name>.log。
set -u
cd "$(dirname "$(readlink -f "$0")")"
HERE=$(pwd)
PY="$Whale_PY"
COINS=BTC,ETH,HYPE,ZEC,xyz:SP500,xyz:XYZ100,xyz:GOLD,xyz:CL
NAMES="depth cascade event_study coinalyze price_move"

script_of() { case $1 in depth) echo depth_collector.py;; cascade) echo cascade.py;; event_study) echo event_study.py;; coinalyze) echo coinalyze_collector.py;; price_move) echo price_move_live.py;; *) return 1;; esac; }
args_of() {
  case $1 in
    depth) echo "--interval 20 --coins $COINS --venues hyperliquid,okx,binance_spot --pidfile run/depth.pid";;
    cascade) echo "--loop 60 --coins $COINS --pidfile run/cascade.pid";;
    event_study) echo "--loop 60 --coins $COINS --pidfile run/event_study.pid";;
    coinalyze) echo "--loop 60 --pidfile run/coinalyze.pid";;
    price_move) echo "--loop 20 --pidfile run/price_move.pid";;
  esac
}
running_any() { pgrep -f "python[0-9.]* .*$(script_of $1)( |$)" || true; }
pid_ok() {  # pidfile 的 pid 仍是本目录下的该脚本
  local n=$1 p; p=$(cat run/$n.pid 2>/dev/null) || return 1
  [ -d /proc/$p ] || return 1
  tr '\0' ' ' < /proc/$p/cmdline | grep -q "$(script_of $n)" || return 1
  [ "$(readlink /proc/$p/cwd)" = "$HERE" ] || return 1
  echo $p
}
do_start() {
  local n=$1 s; s=$(script_of $n) || { echo "unknown $n"; return 1; }
  local other; other=$(running_any $n)
  if [ -n "$other" ]; then echo "REFUSE start $n: already running pid(s) $other"; return 1; fi
  for v in $(compgen -e | grep '^FUSION_' || true); do unset "$v"; done
  setsid nohup $PY $s $(args_of $n) >> run/$n.log 2>&1 < /dev/null &
  sleep 2
  local p; p=$(pid_ok $n) && echo "started $n pid $p" || { echo "FAILED start $n (see run/$n.log)"; return 1; }
}
do_stop() {
  local n=$1 p; p=$(pid_ok $n) || { echo "$n: pidfile stale or not running from $HERE; nothing killed"; return 0; }
  kill $p
  for i in $(seq 1 60); do [ -d /proc/$p ] || { echo "stopped $n pid $p"; return 0; }; sleep 0.5; done
  echo "$n pid $p did not exit within 30s (not force-killed)"; return 1
}
do_status() {
  local n=$1 p; if p=$(pid_ok $n); then echo "$n RUNNING pid $p: $(tr '\0' ' ' < /proc/$p/cmdline)"; else echo "$n NOT RUNNING (from $HERE); any-dir pids: $(running_any $n | tr '\n' ' ')"; fi
}
act=${1:-status}; tgt=${2:-all}
[ "$tgt" = all ] && list=$NAMES || list=$tgt
for n in $list; do
  case $act in
    start) do_start $n;; stop) do_stop $n;; status) do_status $n;;
    restart) do_stop $n || continue
      # coinalyze：旧进程最后一轮的调用仍在 Coinalyze 60s 窗口里，新进程启动即回填，等 65s 避免叠加超 40/分
      [ $n = coinalyze ] && { echo "waiting 65s before starting coinalyze (shared key budget)"; sleep 65; }
      do_start $n;;
    *) echo "usage: $0 start|stop|restart|status <name|all>"; exit 2;;
  esac
done
