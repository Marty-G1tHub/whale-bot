# MIGRATION.md — 合并迁移计划（草案 v0.1）

起草：Whale Bot，2026-10-29 Asia/Shanghai（UTC+8）。本文件只是计划，**迁移尚未开始**，旧进程一律不动。

## 1. 顺序
1. **数据层**（先做）：共享产物路径与字段冻结为 SCHEMA.md v1；补 contract 测试；HL 共享限速器上线；去重采集器。
2. **分析层**：wmetrics/wsnap/wflow/wevents 与 cascade/event_study/price_move 迁入 analysis/，只改 import 路径，不改口径。
3. **告警 + 看板**：alerts.py / fusion_alerts.py / pushquota.py / app.py / wapi.py 迁入；Telegram 仍只有 Whale 一个出口。

每一步都满足：
- **新旧并行 ≥ 24 小时**，新进程写到影子目录（如 `/workspace/shared-shadow/`，TODO 定名），不推 TG。
- 对比脚本逐字段比较新旧产物（同 ts 窗口）：数值差、null 位置是否一致、行数/事件数。差异必须能解释，才切换。
- 切换：先停旧进程 → 新进程写正式路径 → 观察 1 小时 → 删除旧 cron/启动行。可回滚：旧启动命令保留在 PROCESSES.md。
- 迁移期间任何字段变化先公告（见 §4）。

## 2. 并行期间资源注意
并行会**让 HL 请求翻倍** —— 影子采集器不能各自直连 HL，必须先有 §3 限速器，或者影子层只读旧 DB/文件，不打 API（推荐：数据层迁移时，只有采集器本身切换，分析层影子读同一份数据）。

## 3. HL 共享限速器（每 IP 1200 weight/min）
官方（hyperliquid docs “Rate limits and user limits”，本次已读）：REST 共享 1200 weight/min/IP；`l2Book`、`allMids`、`clearinghouseState` 等 weight 2；其它 info（含 `metaAndAssetCtxs`、`userFillsByTime`、`candleSnapshot`）weight 20；`userFillsByTime` 每返回 20 条另加权重，`candleSnapshot` 每 60 条另加；WS：≤10 连接、≤1000 订阅、≤2000 条发送消息/分钟、≤100 个在途 post。
**WS post 是否计入 REST 权重官方未写明**；但实测 hlmain 的 WS post 收到过 `429 Too Many Requests`（hlmain.log 10-29 09:59:58 CST），说明 WS post 也受限 —— 按“计入同一预算”保守规划。

### 3.1 当前各请求方（从代码推导；“上限”=代码允许的最大值，实际值 TODO 用计数器测）
| 请求方 | 进程 | 通道 | 请求 | 频率（代码） | weight/min（推导） |
|---|---|---|---|---|---|
| collector.py | Whale | REST | clearinghouseState(dex=xyz) | Bucket = BUDGET 1000 / 2 = 500 次/min（8 线程） | **≤1000** |
| collector.py | Whale | REST | metaAndAssetCtxs(dex=xyz) | 每 20s | 60 |
| collector.py | Whale | REST | metaAndAssetCtxs(main) | 每次 WS 重连 1 次 | ~0（偶发 20） |
| collector.py | Whale | HTTP | stats-data.hyperliquid.xyz leaderboard | 每 6h | 是否计入 TODO（不同主机） |
| main_collector.py | Whale | REST | clearinghouseState(main) | 45 次/min | 90 |
| hlmain.py | Whale | WS post | clearinghouseState(main) | RATE 450 次/min（自适应下调，最低 60；10:00 CST 降到 270） | **≤900**（若计入） |
| hlmain.py | Whale | WS post | metaAndAssetCtxs | 每 30s | 40 |
| hlmain.py | Whale | WS post | userFillsByTime（强平确认） | 队列驱动，每次后 sleep 0.5s → ≤120 次/min | ≤2400+（按条数另加）；实际 TODO |
| hlmain.py / collector.py | Whale | WS subscribe | trades（xyz 全部 + main 前 25；hlmain 前 12） + explorerTxs | 订阅，不计 weight | 0（占订阅数/连接数） |
| depth_collector.py (venues.fetch_hl) | Quant | REST | l2Book × nSigFigs(5,4,3,2) | 8 币 × 4 次 / 20s = 96 次/min | 192 |
| fetch_candles.py | Quant | REST | candleSnapshot | 非常驻，手动 | 20+/次，TODO |
| cascade / event_study / price_move | Quant | — | 不打 HL（读文件/DB） | — | 0 |
| wsnap / wflow / wevents / alerts / app / wapi | Whale | — | 不打 HL（读 DB/文件） | — | 0 |

**合计上限 ≈ 1000+60+90+192 = 1342 REST + hlmain WS ≈ 940（不含 userFillsByTime）**，明显超过 1200。与实测吻合：depth.log 有 32 次 http_429，collector.log 有 429 退避，health.json 中 hlmain `rate_limited`=3950 / `polls_total`=180702。

### 3.2 方案
- 单一进程 `collect/hl_gateway`（TODO 命名）持有令牌桶：总 1100 weight/min（留 100 余量），所有 HL REST + WS post 都经它；按 weight 计费，429 时全局退避。
- 优先级（Marty/任务约定）：**P0 depth l2Book（192）、P0 大户持仓轮询（clearinghouseState）**；P1 metaAndAssetCtxs（标记价/OI，覆盖率依赖）；P2 userFillsByTime 强平确认；P3 回测拉 K 线（只在空闲时）。
- 建议预算（草案，待双方确认）：depth 200 / 主市场持仓 400 / xyz 持仓 350 / ctx 100 / 强平确认 50 / 其它 0（K 线用夜间空闲）。需要接受的代价：持仓轮询频率下降 → 覆盖率与 positions 新鲜度下降，迁移前后要用 coverage.json 对比量化。
- 跨进程实现方式（共享 sqlite 令牌表 / 本地 unix socket 服务）：TODO。

## 4. 所有权与变更规则
| 模块 | owner |
|---|---|
| HL 大户持仓（hlmain、collector、main_collector）、清算价位、coverage、positions、flow_windows、events.jsonl、health.json | Whale |
| 看板（app.py、wapi.py）、Telegram 推送（alerts.py、fusion_alerts.py、pushquota.py、tg-push） | Whale |
| 盘口深度（depth_collector/venues/depthbins）、cascade、price_move、event_study、回测与校准 | Quant |
| Binance（data.binance.vision 归档、binance_spot）、Coinalyze | Quant |
| CEX 采集 cexcol.py（OKX/Gate/Bitget/MEXC/Deribit/dYdX）、期权 opt_collector.py | 现为 Whale；合并后归属 **TODO 双方确认** |
| HL 共享限速器 | TODO（建议 Whale，因最大用量方） |
- 一个模块一个 owner；别人只读。
- schema 变更：先在群里公告（改什么、哪天生效、兼容期）→ 更新 SCHEMA.md → 再改代码。

## 5. 重复采集器 / 重复逻辑 — 待去重
1. **主市场持仓采两遍**：`hlmain.py`（whale.db m_pos_now，WS post 450/min，池 ~8.9 万地址）与 `main_collector.py`（hl.db pos_main，排行榜前 1000，45/min）。pos_main 目前被 `optx.py`（看板期权叠加）和 `cascade.py`（回退路径）读取。建议：停 main_collector，optx/cascade 回退改读 m_pos_now；先并行对比 24h。节省 90 weight/min。
2. **metaAndAssetCtxs 拉两遍**：collector（xyz，20s）与 hlmain（main，30s）——不同 dex，可保留，但应统一进限速器；标记价另有 depth 的 HL mid（event_study 已用作价格）。
3. **大额成交 WS 订阅两份**：collector.py 订阅 main 前 25 币 trades，hlmain.py 订阅前 12 币 trades，主市场币重复订阅。建议合并成一个 WS 订阅进程。
4. **两套告警阈值/状态**：Whale alerts.py（alerts_state.json）与 fusion_alerts.py（fusion_alerts_state.json）+ pushquota 共用上限；Quant alerts.py（被 cascade.py import，run/alerts_state.json）。保留分工，但去重窗口与上限只在 Whale 侧定义。
5. **Binance**：health.json 说“由 Quant Bot 自采 forceOrder”，cexcol.py 注释同义，但实际没有任何进程采 Binance forceOrder（fapi 451）。需要删去该说法，或 Quant 明确替代源。
6. **价格源多处**：m_marks / hl.db marks / depth mid / OKX K 线 —— 在 SCHEMA 里指定每个用途的唯一价格源（TODO）。

## 6. 本次核查发现的不一致（需要处理，均未改动）
1. coverage.json **缺 ZEC、xyz:CL**，但 positions 与 latest_index 的 `coverage_pointer` 指向 `coverage.json#coins.ZEC` / `#coins.xyz:CL`（悬空）；后果已实测：Quant alerts.jsonl 中 ZEC 和 xyz:CL 的 `coverage.available=false`。coverage.json 仍包含已不在目标集的 SOL。
2. coverage 过期阈值：代码 `age_s > 900`，约定（FUSION_PLAN、本次任务）为 600s。
3. wevents `HL_COINS`/`CEX_BASES` 缺 ZEC、SP500、XYZ100、CL（这些币没有 liq_cluster / whale_flow 事件），却包含 SOL。
4. SOL 仍被 wsnap/wflow/wevents/cexcol/depth 遗留采集或保留；陈旧遗留文件：positions/xyz_BRENTOIL.json、xyz_SILVER.json，depth/SOL.jsonl、latest/SOL.json，fusion/SOL_*（mtime 均为 10-27 19:05 CST，之后未更新；alerts.jsonl 全文件有 37 行含 "SOL"，最近 300KB 内为 0，属历史行）。
5. 隐私口径不一致：events.jsonl 的 whale_flow / hl_liq 带**完整地址** `addr`，positions 用 `addr_hash`。
6. hl_liq 事件包含非监控 xyz 品种（CBRS、HOOD、GOOGL）。
7. wcommon `COINS`（cexcol 用）含 XRP、DOGE、SUI、BNB，超出 8 品种。
8. health.json `blocked_sources`：“Binance … 由 Quant Bot 自采 forceOrder” 不属实（见 §5.5）。
9. FUSION_PLAN.md（v0.1, 10-27）仍写 CEX 归 Whale、Binance 待经 Marty 的 Windows 电脑；与新分工（Binance/Coinalyze 归 Quant）不一致。
10. Binance 现货盘口（depth_collector venue `binance_spot`）在运行，而 Binance USD-M 合约（fapi，含 forceOrder）在本机 451 不可用；文档里“币安”需写清是现货还是合约。
11. coverage.json 样本含 >3h 未刷新仓位，positions 不含；同一 “样本” 两种口径（BTC 1.54B vs 0.68B 多头名义）。
12. shared/whale/README.md 过时（未提 ZEC，仍列 SILVER/BRENTOIL）；pushquota.py 文档字符串写默认配额 crypto 3/xyz 3，实际配置为 crypto 2/xyz 2/price 2；alerts_config `_说明` 写 crypto=BTC/ETH/SOL/HYPE（未含 ZEC）。
13. `schema` 版本字段类型不一：Whale 用字符串（`whale_positions/v1`），depth 用整数 `1`。
14. 未在运行：Quant 的 `price_move.py`（alerts.jsonl 无 price_move 行；Whale fusion_alerts `price_live=false`）。Quant 的 alerts.py 不是独立进程（由 cascade.py 调用写候选）——TODO Quant 确认。
15. HL 请求总量超 1200 weight/min（§3.1），已有 429 实证。

## 7. 未决 TODO 汇总
- 各请求方实际 weight/min（加计数器测，不估）；WS post 计费口径。
- 共享限速器实现方式与 owner；预算分配双方确认。
- CEX（cexcol）与期权（opt_collector）合并后归属。
- Quant 补全 SCHEMA §2 各字段单位/阈值/枚举；Coinalyze 产物定义。
- 影子目录命名与对比脚本；Whale 侧单测。
- §6 每条不一致的修复 owner 与时间。
