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
# 启动全部后台服务 (幂等: 已在运行则跳过).  停止: pkill -f "python collector.py"; pkill -f opt_collector.py; pkill -f "python alerts.py"; pkill -f "uvicorn app:app"
cd "$Whale_HL_PROBE"
pgrep -f "python collector.py" >/dev/null || nohup .venv/bin/python collector.py >> collector.log 2>&1 &
pgrep -f "opt_collector.py" >/dev/null || nohup .venv/bin/python opt_collector.py >> opt_collector.log 2>&1 &
# 2026-10-29 停用: main_collector.py(REST, 前 1000 排行榜地址, ~90 weight/min) 与 hlmain.py(全池 WS post) 重复; optx.py 已改读 whale.db m_pos_now.
# pgrep -f main_collector.py >/dev/null || nohup .venv/bin/python main_collector.py >> main_collector.log 2>&1 &
pgrep -f "uvicorn app:app" >/dev/null || ./run_app.sh
pgrep -f "python alerts.py" >/dev/null || nohup .venv/bin/python alerts.py >> alerts.log 2>&1 &
# ---- Whale Bot 扩展 (HL 主市场大户/清算 + 多交易所公开数据 + 事件导出 + 只读API:8766), 只读分析, 无交易密钥; 日志 h*.log/cexcol.log/wevents.log/wapi.log
pgrep -f "python hlmain.py" >/dev/null || nohup .venv/bin/python hlmain.py >> hlmain.log 2>&1 &
pgrep -f "python cexcol.py" >/dev/null || nohup .venv/bin/python cexcol.py >> cexcol.log 2>&1 &
pgrep -f "python wevents.py" >/dev/null || nohup .venv/bin/python wevents.py >> wevents.log 2>&1 &
pgrep -f "uvicorn wapi:app" >/dev/null || nohup .venv/bin/python -m uvicorn wapi:app --host 0.0.0.0 --port 8766 >> wapi.log 2>&1 &
# ---- 持仓快照导出 (只读 DB -> /workspace/shared/whale/positions/, 每 60s) + 融合告警消费者 (默认 dry-run, 见 fusion_alerts.py)
pgrep -f "python wsnap.py" >/dev/null || setsid nohup .venv/bin/python wsnap.py >> wsnap.log 2>&1 &
pgrep -f "python wflow.py" >/dev/null || setsid nohup .venv/bin/python wflow.py >> wflow.log 2>&1 &
pgrep -f "python fusion_alerts.py" >/dev/null || setsid nohup .venv/bin/python fusion_alerts.py --live >> fusion_alerts.log 2>&1 &
# ---- quant 侧 (whale-bot/quant/ctl.sh; 10-29 起): 只拉起没在跑的
for n in depth cascade event_study coinalyze price_move; do
  "$Whale_QUANT/ctl.sh" status $n | grep -q RUNNING || "$Whale_QUANT/ctl.sh" start $n
done
# 看门狗/开机恢复: /workspace/whale-bot/tools/boot.sh (venv 检查 + 本脚本 + watchdog.sh)
