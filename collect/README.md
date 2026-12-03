# collect/ — 采集层（待迁入，当前未迁移）

每个采集器独立进程，写心跳，失败不用旧值填充。所有 HL 请求将来统一走共享限速器（见 docs/MIGRATION.md §3）。

| 将迁入的脚本 | 当前路径 | owner | 产物 |
|---|---|---|---|
| hlmain.py（主市场大户持仓轮询、强平确认、大额成交 WS） | /workspace/whale-bot/hl-probe/hlmain.py | Whale | whale.db m_pos_now/m_pos_hist/m_marks/m_cov/hl_liq/m_big |
| collector.py（xyz 地址池+持仓轮询、marks、cov、fills WS、排行榜种子） | /workspace/whale-bot/hl-probe/collector.py | Whale | hl.db addrs/pos_now/pos_hist/marks/cov/fills |
| main_collector.py（主市场排行榜前 1000 低速采样） | /workspace/whale-bot/hl-probe/main_collector.py | Whale | hl.db pos_main/pm_state —— **与 hlmain 重复，待去重**（见 MIGRATION §5） |
| cexcol.py（OKX/Gate/Bitget/MEXC/Deribit/dYdX 强平/OI/资金费/多空比/大单） | /workspace/whale-bot/hl-probe/cexcol.py | Whale（现状）→ 合并后 CEX 归属待定，TODO 双方确认 | whale.db cex_* |
| opt_collector.py（Deribit+OKX 期权成交/OI） | /workspace/whale-bot/hl-probe/opt_collector.py | Whale | hl.db opt_trades/opt_oi |
| depth_collector.py + venues.py + depthbins.py（HL/OKX/binance_spot 盘口分档） | /workspace/whale-bot/quant/ | Quant | /workspace/shared/depth/ |
| fetch_binance_hist.py（data.binance.vision 历史归档） | /workspace/whale-bot/quant/ | Quant | whale-bot/quant/data/binance_hist/ |
| fetch_candles.py（HL/OKX K 线，回测用，非常驻） | /workspace/whale-bot/quant/ | Quant | whale-bot/quant/data/*.csv |
| Coinalyze 采集（尚不存在；/workspace/shared/coinalyze/ 目录未创建） | — | Quant | TODO |

不接入：Binance fapi（HTTP 451）、Bybit（HTTP 403）——地域封锁，不绕过。
