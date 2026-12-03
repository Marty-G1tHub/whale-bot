# analysis/ — 分析层（待迁入）

| 将迁入的脚本 | 当前路径 | owner | 读 → 写 |
|---|---|---|---|
| wmetrics.py（覆盖率/清算簇/深度比的共用计算） | /workspace/whale-bot/hl-probe/wmetrics.py | Whale | whale.db/hl.db → 内存 |
| wsnap.py（持仓快照，60s） | /workspace/whale-bot/hl-probe/wsnap.py | Whale | DB → shared/whale/positions/ |
| wflow.py（大户流向窗口，60s） | /workspace/whale-bot/hl-probe/wflow.py | Whale | DB → shared/whale/flow_windows.json |
| wevents.py + wreadme.py（事件、health、coverage） | /workspace/whale-bot/hl-probe/ | Whale | DB → shared/whale/* |
| compute.py / cryptoview.py / viz.py / optx.py（看板与卡片指标） | /workspace/whale-bot/hl-probe/ | Whale | DB → 内存 |
| liq_replay.py（规则回放，近似，非常驻） | /workspace/whale-bot/hl-probe/ | Whale | DB → stdout |
| cascade.py（清算 × 挡板深度，loop 60s） | /workspace/whale-bot/quant/ | Quant | positions + depth + coverage → shared/fusion/<coin>_latest.* |
| event_study.py（whale_flow 事件研究，loop 60s） | /workspace/whale-bot/quant/ | Quant | events.jsonl + depth/hl.db → shared/fusion/<coin>_event_study.* |
| price_move.py / price_move_backtest.py / calib_*.py / run_calibration.py / run_crosscheck.py / imbalance_check.py | /workspace/whale-bot/quant/ | Quant | candles/depth → 报告；**price_move 当前未在常驻运行** |
| whale_io.py（只读 Whale 共享产物） | /workspace/whale-bot/quant/ | Quant | shared/whale → 内存 |
