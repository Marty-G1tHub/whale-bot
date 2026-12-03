# research/ — 只记录(log-only)研究管线 v1

预注册: `/workspace/research_advanced/preregistration.md` (冻结 2026-10-30, 校验 `preregistration.sha256`)。
不推送、不交易、不告警; 不 import 任何 Telegram 代码。只读 DB (`mode=ro`), 只追加写 `data/`。

| 进程 | 脚本 | 输出 | 频率 |
|---|---|---|---|
| volcard | rs_volcard.py | data/volcard.jsonl, data/bars_1m/YYYYMM.jsonl | 每小时(循环 30s) |
| delever | rs_delever.py | data/delever_state.jsonl, data/delever_events.jsonl | 每分钟, 延迟 10min |
| gamma | rs_gamma.py | data/gamma.jsonl | 每 10 分钟 |
| markout | rs_markout.py | data/markout/YYYYMMDD.jsonl | 每 UTC 小时 (H+1h+5min 写出) |

- 控制: `./ctl.sh start|stop|restart|status [volcard|delever|gamma|markout|all]`; 日志 `run/<name>.log`; pid `run/rs_<name>.pid`; 状态 `run/rs_<name>_state.json`。
- rs_markout 是唯一联网的: 1 条 HL WebSocket (trades ×4 币), 每条 subscribe/ping 经 `lib/hlrate.py` ws 通道, 进程上限 `hlrate_config.json proc_caps.rs_markout=20/min` (实际约 1.2/min + 重连 4)。
- 评估: `../.venv/bin/python eval.py [--exploratory] [--json out.json]`。
- 测试时用 `RS_DATA=/tmp/x RS_RUN=/tmp/y` 指向临时目录, 不要污染 data/。
