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
# Research 只记录(log-only)进程控制。无推送, 无 Telegram。预注册: /workspace/research_advanced/preregistration.md
# 用法: ./ctl.sh start|stop|restart|status <volcard|delever|gamma|markout|all>
# 输出: research/data/*.jsonl (只追加), 日志 research/run/<name>.log, pid research/run/rs_<name>.pid
set -u
cd "$(dirname "$(readlink -f "$0")")"
HERE=$(pwd); PY="$Whale_PY"
NAMES="volcard delever gamma markout"
mkdir -p run data
script_of() { case $1 in volcard|delever|gamma|markout) echo rs_$1.py;; *) return 1;; esac; }
running_any() { pgrep -f "python[0-9.]* .*$(script_of $1)( |$)" || true; }
pid_ok() { local n=$1 p; p=$(cat run/rs_$n.pid 2>/dev/null) || return 1
  [ -d /proc/$p ] || return 1; tr '\0' ' ' < /proc/$p/cmdline | grep -q "$(script_of $n)" || return 1
  [ "$(readlink /proc/$p/cwd)" = "$HERE" ] || return 1; echo $p; }
do_start() { local n=$1 s; s=$(script_of $n) || { echo "unknown $n"; return 1; }
  local o; o=$(running_any $n); [ -n "$o" ] && { echo "REFUSE start $n: already running pid(s) $o"; return 1; }
  env -u RS_DATA -u RS_RUN setsid nohup $PY $s >> run/$n.log 2>&1 < /dev/null &
  sleep 2; local p; p=$(pid_ok $n) && echo "started $n pid $p" || { echo "FAILED start $n (see run/$n.log)"; return 1; }; }
do_stop() { local n=$1 p; p=$(pid_ok $n) || { echo "$n: not running"; return 0; }; kill $p
  for i in $(seq 1 40); do [ -d /proc/$p ] || { echo "stopped $n pid $p"; return 0; }; sleep 0.5; done; echo "$n pid $p did not exit in 20s"; return 1; }
do_status() { local n=$1 p; if p=$(pid_ok $n); then echo "$n RUNNING pid $p"; else echo "$n NOT RUNNING; any-dir pids: $(running_any $n | tr '\n' ' ')"; fi; }
act=${1:-status}; tgt=${2:-all}; [ "$tgt" = all ] && list=$NAMES || list=$tgt
for n in $list; do case $act in start) do_start $n;; stop) do_stop $n;; status) do_status $n;; restart) do_stop $n && do_start $n;; *) echo "usage: $0 start|stop|restart|status <name|all>"; exit 2;; esac; done
