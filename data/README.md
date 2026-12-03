# data/ — 数据层指针（不在这里放数据）

数据仍在原位置，本目录只做索引；字段定义见 ../docs/SCHEMA.md。

| 位置 | 生产者 | owner |
|---|---|---|
| /workspace/shared/whale/（coverage.json, health.json, events.jsonl, flow_windows.json, positions/, README.md） | wevents.py / wsnap.py / wflow.py | Whale |
| /workspace/shared/depth/（<coin>.jsonl, latest/, status.json, archive/, README.md） | depth_collector.py | Quant |
| /workspace/shared/fusion/（<coin>_latest.*, <coin>_event_study.*, alerts.jsonl, ALERTS.md） | cascade.py / event_study.py / alerts.py(Quant) | Quant |
| /workspace/whale-bot/hl-probe/data/whale.db、hl.db（sqlite，WAL） | hlmain/cexcol/wevents、collector/main_collector/opt_collector | Whale（Quant 只读 mode=ro） |
| /workspace/whale-bot/quant/data/（binance_hist/, *.csv, calibration_results.json；10-29 由 quant-bot/fusion/data 复制） | fetch_* / run_calibration.py | Quant |
| /workspace/shared/coinalyze/ | 尚不存在 | Quant（TODO） |

禁止：读取或复制 `/workspace/shared/secrets/*`、`/workspace/whale-bot/tg-push/secrets/*`。
