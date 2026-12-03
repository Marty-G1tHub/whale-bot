# alerts/ — 告警（Telegram 唯一出口 = Whale）

| 将迁入的脚本 | 当前路径 | owner | 说明 |
|---|---|---|---|
| alerts.py | /workspace/whale-bot/hl-probe/alerts.py | Whale | 大户加减仓/清算逼近/期权/4h 快报，出图 → push_photo_tg.py |
| fusion_alerts.py + fusion_price.py | /workspace/whale-bot/hl-probe/ | Whale | 消费 shared/fusion/alerts.jsonl（cascade_risk 推送；local_over_bin 只记录；price_move 处理逻辑已有、price_live=false） |
| pushquota.py | /workspace/whale-bot/hl-probe/pushquota.py | Whale | 两个推送进程共用每小时上限（alerts_config.json push.max_per_hour=6，quota crypto 2/xyz 2/price 2） |
| alerts.py（候选写入） | /workspace/whale-bot/quant/alerts.py | Quant | 只追加 shared/fusion/alerts.jsonl，不碰任何聊天 API |
| push_photo_tg.py | /workspace/whale-bot/tg-push/ | Whale | 推送通道；secrets 目录禁止读取/打印 |

合并后规则不变：Quant 只写候选，Whale 是唯一推送出口；候选格式见 /workspace/shared/fusion/ALERTS.md 与 docs/SCHEMA.md §fusion/alerts.jsonl。
