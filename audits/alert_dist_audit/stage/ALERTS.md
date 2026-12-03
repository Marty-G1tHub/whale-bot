# 告警候选文件（Quant Bot 写，Whale Bot 读并发 Telegram）

路径：`/workspace/shared/fusion/alerts.jsonl`（仅追加；一行一条 JSON）。
**Telegram 只有一个出口：Whale Bot。** Quant 只写候选，不下发、不碰任何聊天 API。

## Whale 侧约定（已对齐）
- 跳过：`as_of` 早于当前超过 **10 分钟**，或缺少 `px_now` / `levels`。
- 按 `id` 去重（同一条件不要重复推送）。

## 何时会写（只在这些真实标记成立时，绝不编造）
来源：`cascade.py` 对清算密集区 × HL 挡板深度的分析。阈值写在每次 `<coin>_latest.json` 的 `rules` 字段，是**经验设定、未经回测**。

| kind | 触发条件 | 含义 |
|---|---|---|
| `cascade_risk` | 某侧累计标记为 `high` 或 `possible`（见下），且累计清算额 ≥ $50k | 累计清算额相对累计挡板深度偏高；**可能**形成连环压力，不是下单信号 |
| `local_over_bin` | 某档 `local_exceeds=true`（该档清算额 ≥ 该档深度上界），且该档清算额 ≥ $50k | 价格穿过该档的局部可能；**不等于**连环爆仓（看累计标记） |

累计标记（与 cascade 文档一致）：
- `high`：累计清算额 / 累计深度**上界** ≥ 1.0（即使按最大可能深度也挡不住）
- `possible`：累计清算额 / 累计深度**下界** ≥ 1.0，或 / 上界 ≥ 0.5
- 深度缺失或只有更远档未知 → 标记为 `unknown`，**不发告警**
- HL 深度已陈旧（`stale`）→ **整次不发**
- 分析 `ok=false` → **不发**

同一 `id` 默认至少隔 **15 分钟** 才复述；唯一例外是 flag **升级**（possible/local_exceeds → high）时立即写。levels、比值、摘要变化**不再**触发提前写（2026-10-29 10:35 UTC+8 起；此前因 levels 随 mid 变化，几乎每分钟复写）。Whale 仍应用自己的 id 去重。

## 每行必填字段
| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | string | 稳定唯一键，供 Whale 去重。形如 `cascade_risk:{coin}:{side}`（r4 起；旧 `…:to_{pct}`）或 `local_over_bin:{coin}:{side}:k{n}` |
| `ts` | int | 写出时刻，UTC 毫秒 |
| `coin` | string | HL 币名，如 `xyz:GOLD` / `BTC` |
| `kind` | string | `cascade_risk` \| `local_over_bin` |
| `px_now` | number | 分析用的 HL mid（必有；缺失则本模块不写） |
| `levels` | number[] | 关键健价位列表（档外沿或档中心+外沿）。多头在 mid 下方，空头在上方 |
| `as_of` | int | 分析生成时刻（`generated_ts`），UTC 毫秒。Whale 用它判断是否过期 |
| `source` | string | 固定 `quant-bot/fusion/cascade` |
| `sample_n` | int | **有清算价的仓位数**（参与比值的样本；无清算价的未计入） |
| `coverage` | object | 覆盖率。`available`；`long_cov`/`short_cov`=本分析样本名义/(OI/2)；`whale_published` 若有则附 Whale 完整样本覆盖；不可用时 `available=false`+`note`，不编造 |
| `summary` | string | **一句**中文结论：含方向、比值或局部超档数字、样本数、深度是 exact 还是 bounds；明确“非交易建议”；bounds 时写明“深度仅有区间” |

可选（Whale 可忽略）：`side`、`flag`、`evidence`（便于核对，不含推断）。

## 示例
```json
{"id":"local_over_bin:xyz:GOLD:long:k9","ts":1793093400000,"coin":"xyz:GOLD","kind":"local_over_bin","px_now":3999.45,"levels":[3819.47,3819.47],"as_of":1793093399000,"source":"quant-bot/fusion/cascade","sample_n":446,"coverage":{"available":true,"long_cov":0.84,"short_cov":0.96,"source":"shared/whale/coverage.json"},"summary":"xyz:GOLD 多头清算→砸 bid：4.0–4.5% 档局部超档（清算 2.14M ≥ 深度上界 0.43M，下界 0.15M，q=bounds）；累计标记仍为 low（乐观~悲观=0.20~0.50），不等于连环爆仓；样本有清算价 446 个；深度仅有区间(bounds)，比值给上下界，不做插值。非交易建议。"}
```

## 不会出现的情况
- 没有真实 `high`/`possible`/`local_exceeds` 却写告警
- 深度陈旧或分析失败时硬写
- `px_now` 或 `levels` 为空
- 用插值/补 0 把 bounds 变成精确值后再报警
- Quant 自己发 Telegram 或调用聊天 API

## price_move xyz 重开保护（2026-10-29）
生产端行若带 `push_suppressed`（当前仅 "reopen_guard"），fusion_alerts 记录为 recorded、不推送、不进快报。规则：xyz:SP500/XYZ100/GOLD/CL，18:00 America/New_York 周日–周四 + 120 分钟（EDT 06:00–08:00 CST，EST 07:00–09:00 CST）。

## r4 可达性规则（2026-10-29 18:xx CST 起）
**起因**：旧口径的关键位/清算价位大多在当天走不到的距离（审计：卡片价位只有 38% 在 1x 日波幅内；>1x 的价位 4h 命中 0/419）。
- **日波幅 dr** = 最近 14 个完整 UTC 日 HL 1d K 线 (高-低)/开 的中位数（%），每日刷新：`/workspace/hl-unified/lib/dailyrange.py` → `/workspace/shared/ranges/daily_range.json`。取不到或 >36h → `null`，相关告警**不发**、卡片不分层（不猜值）。
- **按 dr 缩放是本项目自研设计，不是行业标准。** 参考：CoinGlass 固定 ±2% 窗口；Blocklens 全地址、可剔除前 20 大、峰间距 ≥3%、清算簇是"加速"而非"磁吸"；Hyperdash 30 分钟冷却 + 重新武装；Bookmap 挂单墙 20%/10% 过滤。均不按 ATR/日波幅缩放。
- `cascade_risk`（quant/alerts.py）：只看外沿 ≤1x dr（容差 1.05）的风险档；取**最近**的风险档为价位；`levels` 只列 1x 内前 3 个风险档。措辞固定"若价格触及 X 可能加速清算（非目标价）"。`high` 要求路径上每一档深度 `q=exact`，否则降为 `possible`（evidence.raw_flag 保留原标记）。evidence 增加 `dr_pct`/`pick_x`/`pick_dist_pct`/`depth_exact`/`data_type="模型估算"`。无 dr → 不写。
- `local_over_bin`：只看 1x 内的档。
- Whale 侧（fusion_alerts.py）：id 冷却之外，同币同侧需"重新武装"才再推：距上次 ≥35 分钟无该侧候选，**或**新价位比上次近 ≥0.25x dr；否则记 `not_rearmed`。caption 与卡片标注"数据类型：模型估算 · 覆盖 多x%/空y%"。
- Whale 侧清算逼近（hl-probe/alerts.py，实际持仓）：near = 单笔 ≥$300K 清算价在 0.5x dr 内；band = 1x dr 内累计 ≥ max(OI×0.5%, $1.5M)；>1x 永不触发；档位记忆 60 分钟无触发才清除（原 15 分钟；回放 48h 推送 77→44）。卡片/快报只列 1x 内价位（日内 ≤0.5x / 当日 ≤1x，每侧 ≤3 个、间距 ≥0.2x），>1x 只给合计金额；最近爆仓取全部采样持仓并给金额，另给剔除前 20 大后的最近价；去掉"平均爆仓"；挂单墙用 HL 实际 L2（可撤），盘口没覆盖到的距离为 null。每条推送标注数据类型（实际持仓/模型估算）与覆盖率。HL 大仓位部分清算，金额为上限口径。
