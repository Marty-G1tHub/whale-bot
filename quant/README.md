# quant（原 /workspace/quant-bot/fusion，10-29 迁入；只读分析，不下单）
- `depth_collector.py` 深度采集（`--once` 单次；默认 20s 轮询；`--venues hyperliquid,okx[,binance]`）
- `depthbins.py` / `venues.py` 分档与抓取；`cascade.py` 清算×深度；`event_study.py` 事件研究
- 测试：`cd /workspace/whale-bot/quant && /workspace/whale-bot/.venv/bin/python -m pytest -q tests`（10-29：63 passed）
- 运行：常驻 4 个（depth / cascade / event_study / coinalyze），一律用 `./ctl.sh start|stop|restart|status <name|all>`；pidfile `run/<name>.pid`，日志 `run/<name>.log`（logcap 20MB 封顶）。详见 `/workspace/whale-bot/docs/OPS.md`。
