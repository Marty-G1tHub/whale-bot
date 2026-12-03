# 行业成熟做法调研：清算价位 / 大户持仓 / 关键位 / 告警
调研时间：2026-10-29 17:35–18:10（北京时间）。规则：每条结论只引用本次实际 WebFetch 打开过的页面；只在搜索摘要里看到、没打开过的标为【未核实】。

## 0. 结论速览
1. 成熟产品不会把所有清算价都推出来。它们先划一个距现价的窗口再挑价位：
   - CoinGlass Liquidation Levels：关键位表默认只列 ±2% 内，可切换 ±1%…±8%；"磁吸区"只取 ±10% 内每侧最强的 3 个；"近场平衡"只看 ±3%。
   - CryptoKeyhole：图表只展示距现价 5% 以内的价位。
   - Blocklens：地图画 ±50%，更远的不画，只在汇总里给"超出范围"的总额。
2. 没有一家把"加权平均爆仓价"当成关键位展示（在打开过的文档里都没有）。常见做法是：
   - 按价格分桶（Blocklens 桶宽约为价格的 0.25%）；
   - 从现价向外的累计曲线；
   - 每侧前 N 个峰值，且峰与峰之间要有最小间距（Blocklens：最多 5 个，间距至少 3%）。
3. 告警阈值按市场分档，并对照该市场自己的历史基线，不用全市场统一的固定 %。Hyperdash 的做法：
   - 分为 Majors / Large alts / HIP3 / Alts 四档；
   - OI 异动 = 5 分钟变化 ≥ 过去 20 个窗口平均值的 8 倍（HIP3 为 6 倍）；
   - HIP3 成交量对照的是过去 24 小时的节奏；
   - 资金费率用该市场过去 30 天的 98 分位。
   【注意】没有找到任何产品明确用 ATR 或日波幅来缩放价位窗口。按日波幅缩放是我们自己的延伸，方向和"按品种分档"一致，但不能说成行业标准。
4. "最大的 / 最远的簇"不是好的日内目标。
   - Blocklens 用 530 天数据实测：价格触及最大簇的频率并不高于随机价位。簇的作用是让行情加速，而不是把价格吸过去。
   - CoinGlass 自己的回测：价格到达磁吸区的频率，和到达同等距离随机价位差不多。
   - 也就是说，能不能打到主要由距离决定，所以应该优先看最近的、可到达的价位。
5. Hyperliquid 的真实持仓要扫全量地址，并以覆盖率作为发布门槛；只看大户会系统性地把清算位推远。
   - Blocklens：扫约 4 万个持仓 ≥$1k 的地址，任一侧覆盖率低于 99% 就不发布。前 20 大仓位约占 44% 的量，并提供一个"剔除前 20"的开关。
   - CoinClass 只看大户：它的 BTC 清算带分布在 -5% 到 -40%，并且自己注明只能算下限。
6. 实际数据和模型估算必须分开标注。
   - Blocklens 分别标"Hyperliquid — actual positions"和"Binance — model"，重建出来的日期标"Estimate"。
   - CoinGlass 和 Kingfisher 的强度是相对指数，不是美元金额。

## 1. 对比表
| 产品 | 数据来源 | 选哪些价位 / 远近处理 | 告警触发 | 大户加减仓 | 实际 vs 估算标注 | 来源 |
|---|---|---|---|---|---|---|
| CoinGlass 清算热力图 | 模型：用市场数据 + 不同杠杆推算 | 回看 12h–1y；"强度"用相对值看 | 文档里没有价位告警 | — | 原文写明 "predicts…actual number of liquidations will be fewer"，规模只能相对比较 | coinglass.com/liquidation-heatmap-model3；docs.coinglass.com/reference/liquidation-heatmap |
| CoinGlass 清算价位（Liquidation Levels） | 模型：用 OI + 100x/50x/25x 推算 | 关键位表默认 ±2%（可选 ±1–8%），按强度排序，上下各 5 个；"按距离统计强度"分 0–1/1–2/2–3/3–5/5–10%；磁吸区为 ±10% 内每侧前 3；近场看 ±3%；已被价格扫过的价位从剖面里剔除；Tier3 只保留最大的 1/5 | 文档里没有 | — | 强度是相对指数，最强的一档记为 100；"not liquidation orders published by the exchanges"；自己回测"about as often as a random price" | coinglass.com/liquidation-levels?symbol=BTC |
| CoinGlass HL 鲸鱼提醒接口 | 实际：HL 公开持仓 | 只收仓位价值 > $1M 的 | 开仓/平仓事件（position_action 1/2），附带入场价和清算价 | 有，按开/平记录 | — | docs.coinglass.com/reference/hyperliquid-whale-alert |
| Hyblock | 模型：按杠杆分档（高/中/低，或 100/50/25x）和仓位大小分档估算 | 已被价格碰到的价位从剖面中移除；仓位分档越大，显示的价位越少；热力图回看 12h–2y | 【未核实】搜索摘要说支持清算簇告警，页面没打开 | — | 自称 "Estimated…predicting"，"read it as a relative number" | academy.hyblockcapital.com/tools/liquidation-levels；…/liquidation-levels-1；docs.hyblockcapital.com/liquidation-levels；docs.hyblockcapital.com/liquidation-heatmap |
| Kingfisher LiqMap | 模型，引擎专有 | 按杠杆组合筛选（例如 high 90–125x 用于剥头皮，low 2–10x 用于波段）；多品种视图用 % 距离坐标轴 | 文档里没有 | — | "modeled exposure, not a guaranteed liquidation or price target" | docs.thekingfisher.io/products/liquidations/liquidations-maps；docs.thekingfisher.io/products/liquidations-maps |
| Hyperdash | 实际：HL 节点数据 | 清算/止损热力图有 Live、Depth（累计）、Historical 三种，时间粒度 5m/15m/1h/1d；Top Traders 表列出入场价和清算价 | Telegram Flows：清算 ≥$50k 逐笔推送；TWAP 按档设最小名义值（$50M/$25M/$10M），挂单需存活 60 秒；OI 异动 8x（HIP3 6x）并有最小金额和 30 分钟冷却；资金费率用 98 分位，并要求"之前 6 小时低于触发线一半"且需复位后才能再触发 | Position Changes：每行列出"之前仓位 / 变化 / 当前仓位"，窗口 15m–7d | 实际数据 | docs.hyperdash.com/telegram-flows；…/trading-indicators；…/cohorts-top-traders-position-changes；…/alerts-inbox |
| Blocklens | 实际：HL 全量地址；Binance 部分为模型（参数和公式全部公开） | 桶宽约 0.25%；从现价向外累计；每侧最多 5 个峰，间距 ≥3%；只画 ±50%，更远的放进汇总；提供"剔除前 20"开关 | 不做告警（"not a trading signal"） | — | 两个来源分开标注；重建日期标 Estimate；附覆盖率 | docs.blocklens.co/lab/liquidation-map；docs.blocklens.co/api/liquidation-map-api |
| CryptoKeyhole | 模型：用 Hyperliquid 大户持仓 + Bybit 全量清算来校准 | 只展示 5% 以内；做簇测试时取 15% 内最密的 0.5% 带 | — | — | 每小时公布准确率，并和随机基线比较 | cryptokeyhole.com/liquidation-map-accuracy |
| Glassnode | 实际：HL 最大的一批 BTC 仓位，约占可清算 OI 的 90% | "Liquidation Walls" 是累计台阶图；另有按入场价分布的热力图 | — | Long/Short Bias：大户净多空 | 说明数据来自 HL | research.glassnode.com/liquidation-heatmaps |
| CoinClass | 实际：只看大户（50 个仓位） | 每档 2.5% 宽，范围 ±40% | — | — | "lower bound on real liquidation liquidity" | coinclass.com/hyperliquid/liquidation-map |
| Velo | HL 的盘口 / 清算 / 止盈 / 止损热力图 | 页面没有写方法 | — | — | — | docs.velo.xyz/features/chart/heatmap |
| Bookmap | 实际盘口 | 有上下截断（按分位数或绝对量）；可只看最优价附近 N 档；超出交易所推送范围的档位只显示最后一次已知值 | Large Lot Tracker 的显示条件：单笔 ≥ 该价位总量的 20%，且 ≥ 最大档位的 10% | — | 自己承认 LLT 是算法近似 | bookmap.com/knowledgebase/docs/KB-Indicators-LLT；…/KB-SettingUpAndOperating-HeatmapSettings |
| TensorCharts | 实际盘口 | 设最小量过滤；空白区域往往是行情容易急速穿过的地方 | — | — | — | docs.tensorcharts.com/docs/orderbook_heatmap |
| Material Indicators FireCharts | 实际盘口 | 价位分桶宽度随时间周期变化 | — | — | 强调挂单可能被撤、被移动或被吃掉，需要和其他依据共振 | materialindicators.com/firecharts-how-to-see-more-range-in-the-order-book；…/how-to-find-key-resistance-and-support-levels |
| TRDR | 实际清算流 | 可按清算金额（USD）过滤 | — | — | — | docs.trdr.io/…/liquidations |
| Laevitas | 实际：HL 各品种 1 日清算额和最大单笔清算 | — | — | 【未核实】搜索摘要提到有钱包持仓 API | — | v3.laevitas.ch/hyperliquid |

## 2. 直接适用于我们 5 个问题的成熟做法
1. **推送的价位太远**
   - 先按距离窗口筛，再在窗口内按强度排序。CoinGlass 关键位默认 ±2%，磁吸区 ±10% 内每侧前 3；CryptoKeyhole 只展示 5% 以内。
   - 窗口外的不列具体价位，只给一个汇总数（Blocklens 的 beyond_span）。
   - 再加一行"按距离统计强度"（CoinGlass 的 0–1/1–2/2–3/3–5/5–10% 分带），让远近一目了然。
2. **"平均爆仓价"那一行**
   - 改成三样东西：价格分桶、从现价向外的累计金额、每侧前 N 个有间距的峰（Blocklens 的 peaks 和 cum，Glassnode 的 Liquidation Walls）。
   - 打开过的文档里没有任何一家用加权平均爆仓价。
3. **固定 1%/2%/5% 档位**
   - 阈值按品种分档，再对照该品种自己的历史基线（Hyperdash 的分档 + 滚动均值倍数 / 30 天分位）。
   - CoinGlass 也提供 ±1–8% 让用户选。
   - 按日波幅或 ATR 缩放没有找到出处，是我们自己的设计，需要用我们自己的命中率回测来支撑。
4. **级联告警专挑最远那档**
   - 改成取方向上最近的那一簇，加上一个可到达窗口内的累计金额。
   - 依据：Blocklens 和 CoinGlass 的回测都显示，最大或最远的簇并不比随机价位更容易被打到，命中主要由距离决定。
   - 簇的意义是"如果打到会加速"（Blocklens 的结论是 acceleration, not attraction），所以文案要写"若触及会放大波动"，而不是"目标价"。
   - 告警要加冷却和复位条件（Hyperdash：每品种 30 分钟冷却；资金费率需回落到触发线一半以下才能再触发）。
5. **最近清算价只看前 50 / ≥$300k 的仓位**
   - 改用全量地址，并以覆盖率作为门槛（Blocklens：约 4 万个 ≥$1k 的地址，覆盖率 ≥99% 才发布）。
   - 把大户单独标出来，或提供"剔除前 20"的视图。前 20 大约占 44% 的量；它们的价位是真实的，但很个别。
   - 只看大户的地图本身就偏远，应注明是下限（CoinClass 的例子：-5% 到 -40%）。
   - 另外两点要注明：HL 大仓位会被分批清算，所以桶里的金额是上限；全仓保证金的清算价 6 小时内可能漂移 1–2.5%（Blocklens 3.3 节）。
6. **日内层用真实盘口墙**
   - 过滤规则可参考 Bookmap LLT（单笔 ≥ 该价位的 20%，且 ≥ 最大档位的 10%）和 TensorCharts 的最小量过滤。
   - 必须注明挂单可能被撤或被吃掉（Material Indicators）。
7. **大户加减仓**
   - 每行显示"之前仓位 / 变化 / 当前仓位"，窗口 15m–7d（Hyperdash）。
   - CoinGlass 的鲸鱼提醒门槛是 $1M，记录开/平事件，并附入场价和清算价。
   - TWAP 只在挂单存活 60 秒后才推送。
8. **标注规范**
   - "实际持仓"和"模型估算"分开标注。
   - 强度如果不是美元，要注明是相对值。
   - 附上覆盖率，以及数据过旧的提示。

## 3. 已知批评
- Blocklens（自己做过检验）：
  - 530 天内，价格触及最大簇的频率不高于随机价位；
  - 两家第三方地图与 HL 实际多头持仓呈负相关（-0.22、-0.20）；
  - 即便是 HL 的实际数据，对 OI 下降的解释力也只有约 0.1。
- CoinGlass 自己的 FAQ：回测中价格到达磁吸区的频率和随机价位差不多；近场多空倾斜和未来 4–12 小时走势无相关。
- coin-glass.app（第三方，自称与 CoinGlass 无关联）：说模型价位与实际清算偏差 1–3%。这是二手说法，原始研究没有找到【未核实】。
- 交易所推送的清算流有限流，Binance 每秒只推 1 条，所以公开的清算额偏低（Blocklens 和 CryptoKeyhole 都提到）。

## 4. 未核实 / 没打开的
- Hyblock 告警的具体参数；HypurrScan 的清算价字段；Laevitas 持仓 API；Glassnode API 的 100 个价格桶；TRDR Top Levels：都只在搜索摘要里看到。
- Kingfisher 的算法是专有的，没有公开。
- 没有找到任何产品公开按 ATR 或日波幅缩放价位窗口。
