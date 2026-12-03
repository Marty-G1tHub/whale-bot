#!/usr/bin/env bash
# box 重启后一键恢复：检查/重建 venv -> hl-probe/start_all.sh（含 quant ctl.sh 进程）-> 看门狗。幂等，可重复跑。
set -u
T=/workspace/hl-unified/tools
mkdir -p /workspace/hl-unified/run
$T/rebuild_venvs.sh >> /workspace/hl-unified/run/watchdog.log 2>&1 || { echo "venv rebuild failed, see run/watchdog.log"; exit 1; }
/workspace/hl-probe/start_all.sh
sleep 3
/workspace/hl-unified/research/ctl.sh start all   # 只记录研究进程 (已在跑则 REFUSE, 无害)
setsid nohup $T/watchdog.sh > /dev/null 2>&1 < /dev/null &
sleep 1; /workspace/hl-unified/quant/ctl.sh status all; /workspace/hl-unified/research/ctl.sh status all; pgrep -af "tools/watchdog[.]sh"
