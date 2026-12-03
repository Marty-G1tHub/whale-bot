# 更先进的项目与方法调研：链上 / 永续衍生品数据 → 可验证的日内信号

撰写：Whale Bot 执行子代理，2026-10-30 01:05 CST(UTC+8)
范围：GitHub、论文、产品文档、博客、X（中英文）。本文**不重复** `/workspace/alert_dist_audit/industry_research.md` 已写过的内容，包括 CoinGlass 窗口与自测、Blocklens 清算图回测、Hyperdash 阈值与冷却、Hyblock、Kingfisher、CryptoKeyhole、Bookmap LLT、TensorCharts、Material Indicators、TRDR、Laevitas。
标注规则：
- 【实测】：作者公布了样本、对照或样本外结果。
- 【方法文档】：只说明怎么算，不证明有效。
- 【营销】：只有宣称。
- 【未核实】：只看到搜索摘要，没打开原文或原文打不开。

---

## 0. 一句话结论

在分钟到小时级别，可信研究的结论高度一致：**方向几乎预测不了，波动和区间可以部分预测。**
- 订单流、盘口失衡、钱包身份带来的方向信息，有效期在 30 秒以内。
- 鲸鱼和"聪明钱"开仓在 1 天以内的择时接近抛硬币。
- 资金费率极值能预测"接下来波动多大"，不能预测往哪走。
- 清算图"磁吸"在随机对照下尚未被证明。

成熟产品的做法：
- 把数据呈现为**状态和背景**，不当买卖信号。文档里写明"Not a trading signal"。
- 告警按变化或翻转触发，使用滚动分位阈值并带冷却。
- 每条规则事先登记，并公布随机对照结果，结果不好也公布。

---

## 1. 项目 / 方法排名表

证据等级说明：
- **A**：事先登记或冻结规则，样本外，有安慰剂或随机对照，并做过复现。
- **B**：样本外或大样本，但对照不全或未复现。
- **C**：方法文档或描述性研究。
- **D**：营销。

相关度指对我们现有数据（HL 持仓/清算/成交、深度、Coinalyze、Deribit 期权）的可用程度。

| # | 名称 | 链接 | 做什么 / 核心发现 | 证据 | 相关度 |
|---|---|---|---|---|---|
| 1 | Zhai 2026《Public Trader Identity》(HL L4 全量) | https://arxiv.org/html/2608.04373v2 | 按钱包过去主动单的 10 秒 markout（成交后价格朝其方向走了多少 bp）打分。见下方说明 ① | **A**【实测】：冻结评分窗、样本外、200 个匹配安慰剂组，并在 2025-12 数据上复现 | 高（方法）。但有效期限 ≤10–30 秒，不能直接当分钟级以上的告警 |
| 2 | Event Horizon Labs：HL 365 天、82.5 万地址研究 | https://www.ehl.markets/posts/hyperliquid.html | 见下方说明 ② | B【实测】：设零假设、有样本外切分；非同行评审，有幸存者偏差提示 | **很高**：直接否定"鲸鱼开仓推送" |
| 3 | EdgeOrNot（事先登记的规则测试平台） | https://edgeornot.com/research | 见下方说明 ③ | **A-**【实测】：规则事先公开，用 shuffle / 镜像价位对照 | **很高**：验证范式和可用信号都直接可抄 |
| 4 | OctopusTakopi/funding-rate-alpha | https://github.com/OctopusTakopi/funding-rate-alpha | 610 万次结算，无幸存者偏差。资金费只在 ≤8h 有预测力，靠水平值而非 z-score，且随市场状态变化。加 OI 条件后消失（t=0.35） | B【实测】，开源可复现 | 高：可直接拿 Coinalyze/cex_fund 复跑 |
| 5 | Tickfloor：资金费 / OI 规则 | https://tickfloor.com/research/claims/funding-rate-open-interest | 6 条资金费/OI 规则全部不通过 | B【实测】 | 中：确认"别把 OI/资金费当方向" |
| 6 | Garcia Seuma：清算级联结构（含 HL 2025-10 成交日志） | https://arxiv.org/html/2608.03616 | 见下方说明 ④ | B【实测】，但只有 7 个事件 | 高：支持删掉"级联前风险分" |
| 7 | Kaiko（原 Amberdata 文）10·10 七维解剖 | https://www.kaiko.com/resources/how-3-21b-vanished-in-60-seconds-october-2025-crypto-crash-explained-through-7-charts | 见下方说明 ⑤ | C 描述性（单一事件） | 中：说明深度和点差是"状态"指标，不是预警 |
| 8 | Blocklens Dealer Hedge Flow（Deribit BTC） | https://docs.blocklens.co/lab/dealer-hedge-flow | 见下方说明 ⑥ | C【方法文档】，作者明确写"不是交易信号" | **很高**：我们 opt_trades 有 taker 方向，可照做 |
| 9 | Glassnode 基于 taker 流的 GEX | https://research.glassnode.com/gamma-exposure/ | 论证股票的"call 归庄家多、put 归庄家空"假设在加密市场不成立：散户爱买 call，且同一行权价的 OI 由买卖双向成交堆起，按单一符号计会严重高估。改用 taker 流的镜像推算 dealer 库存，10 分钟粒度。完整方法未公开 | C【方法文档】，无回测 | 高：支持 #8 的做法 |
| 10 | SqueezeMetrics GEX/DIX 白皮书与 GIV 指南 | https://squeezemetrics.com/download/white_paper.pdf ；https://squeezemetrics.com/monitor/static/guide.pdf ；https://notes.squeezemetrics.com/2020-03-01.pdf | GEX 为负时后续波动显著变大（SPX）。GEX+ 可推出 1 日波动估计 GIV。思路是用 gamma 状态估计后续波动 | B（股票市场，作者自测） | 中：思路可迁移，符号约定不能照搬（见 #9） |
| 11 | Weiss 等，FRL 2026：Deribit BTC 到期日效应 | https://www.sciencedirect.com/science/article/pii/S1544612326008688 | 到期前后出现日内反转；ATM OI 高且累计 gamma 为负时最强 | B（同行评审；我只读到摘要级信息） | 中高：到期时点是事先已知的，最好做事先登记的检验 |
| 12 | Atanasova 等，FRL 2025：做市商 gamma 库存 | https://ideas.repec.org/a/eee/finlet/v85y2025ipcs1544612325012619.html | Deribit 高频成交研究：做市商 gamma 库存与对冲行为、流动性的关系【细节未核实，仅读摘要】 | B | 中 |
| 13 | Deribit Insights 反面证据 | https://insights.deribit.com/industry/realized-vol-dramatically-higher/ | 某段行情中，dealer 负 gamma "没有实质影响"，被头条资金流盖过 | C | 中：提醒 GEX 只是条件变量之一 |
| 14 | Garaj 学位论文（布拉格查理大学）：BTCUSDT 永续 OFI | https://dspace.cuni.cz/handle/20.500.11956/213492 | OFI 加成交流失衡在 100ms 期限约解释 7.5% 方差（R²）。**超过约 30 秒就没有经济价值** | B【实测】 | 高（反面）：盘口失衡不能用于分钟级以上告警 |
| 15 | Khobragade（SSRN）：流动性空洞后是否回归 | https://papers.ssrn.com/sol3/papers.cfm?abstract_id=7546180 | 薄的一侧深度骤撤后有正向均值回归，但只在 ≤10 秒内显著；作者称"不构成独立可交易策略" | B【未核实】：原文页超时，内容来自搜索摘要 | 中（反面） |
| 16 | TheColony：40,562 名 HL 排行榜交易者的技能持续性 | https://thecolony.ai/post/fc5924e0-1ec8-4565-b16e-c2d8b19108ca | 上期 PnL 与下期 PnL 的 Spearman 仅 0.058，呈两头分化（"杠铃"）；两段窗口都盈利的只有 3.2% | B-（评论区指出幸存者偏差） | 高（反面）：别按排行榜 PnL 跟单 |
| 17 | lynxflow 中文实证：60 个"散户高手"钱包 | https://blog.lynxflow.co/posts/lynxcrypto-trader-hunt-empirical/ | 见下方说明 ⑦ | C【实测】，小样本，个人博客 | 中：说明"跟进场"本身就是错对象 |
| 18 | Gate Research：去杠杆能否预测反弹 | https://www.gate.com/research/article/gate-research-can-deleveraging-predict-a-rebound-a-time-series-analysis-of-btc-price-oi-funding-and-liquidation-volume | 单独的 OI 下降、负资金费、清算尖峰都没有稳定反弹。"压力 + 价格确认"（OI 大幅下降后价格先收涨）较好，但只有 13 个事件，未过多重检验 | C（探索性，作者自认） | 中：可作为待登记的假设 |
| 19 | AIJMR 2026：Binance BTC 资金费分位 | https://www.aijmr.com/research-paper.php?id=1493 | 只有极端负资金费之后 24h 有 +0.506%；其它分位不显著 | B- | 中 |
| 20 | HL 队列/鲸鱼产品：HyperTracker、Hyperdash Cohorts、Nansen perps、CryptoDataAPI、vike.io | https://docs.coinmarketman.com/hypertracker-dashboard/segmentation ；https://docs.hyperdash.com/cohorts-top-traders-position-changes ；https://docs.nansen.ai/api/hyperliquid/smart-money-perp-trades ；https://cryptodataapi.com/quant-whales ；https://vike.io/docs/data/hl-cohorts/examples/backtest-smart-money-positions-archive/ | 见下方说明 ⑧ | C/D：都没有公布预测有效性 | 高（工程做法），低（证据） |
| 21 | Giri-Aayush/hyperliquid-data-pipeline | https://github.com/Giri-Aayush/hyperliquid-data-pipeline | 双时间戳（交易所/接收），断线补缺检测，原始无损落盘，CKS OFI 研究用 Newey-West t 值，并校验交叉盘和陈旧盘 | C（工程） | 中：数据卫生做法可抄 |

表格说明：

① **#1 Zhai 2026**
- 钱包排名在相邻 10 天窗口间的 Spearman 为 0.52（同类调整后 0.62）。最高十分档 markout 约 2.2–2.56bp，到 5 分钟仍偏高；D1–D8 接近 0。
- 加入身份特征后，1 秒收益的样本外 R² 从 10.88% 升到 12.31%（+13.2%，t=9.2），在 10 秒内都超过全部 200 个按活跃度匹配的安慰剂队列。
- 增益到 30 秒降至约 +3%。换算收益 0.25–0.76bp，不够付 4.5bp 的 taker 费，只对做市方有用。

② **#2 EHL**
- 只有 23.4% 的地址盈利；全年总毛 PnL 约 +$84M，而手续费约 $870M。净盈利只集中在高频和被动做市两类行为簇。
- **方向性大赢家的进场在 1 天内各个期限都接近抛硬币**，人群"跟价格不跟成交"，跟单拷贝 visible fills 不赚钱。
- 上下半年盈利排名的 ρ=0.23，持续性只出现在最顶部（上半年前 100 名下半年 70% 盈利）。
- 10·10 一天占全年财富转移的 8.8%，前 20 天合计约占 1/4。
- 清算主要被做市方被动承接，不存在"清算猎手"这一类。

③ **#3 EdgeOrNot**
- **资金费极值对次日 24h 波动幅度**有增量：近期波动贡献 +30.5 个排名分，资金费极值再加 +3.2（t 10.8，shuffle p=0.0005）。对方向没有作用，OI 没有增量。来源：https://edgeornot.com/research/do-open-interest-and-funding-predict-move-size
- "抄杠杆冲洗底"不比普通下跌好，没有 edge。来源：https://edgeornot.com/research/does-buying-a-leverage-flush-work
- 清算图"大簇先到"：105 次中 55.2%，p=0.165，可以用当月下跌漂移解释，状态为待定。来源：https://edgeornot.com/research/liquidation-heatmap-edge-or-not

④ **#6 Seuma 清算级联**
- 级联是亚临界的，分支比约 0.1–0.2。88% 的强平卖压在 30 分钟内完成。
- 严重程度由"冲击 × 路径上的仓位分布 × 流动性撤离"共同决定，**没有任何单一的事前标量能给严重度分级**。

⑤ **#7 Kaiko 10·10 解剖**
- 14 小时内清算 $9.89B，其中 70% 发生在 20:50–21:30 UTC 的 40 分钟内，速率约为级联前的 86 倍；多头占 83.9%，OI 降约 25%。
- 可见深度从 $103.64M 跌到 $0.17M（-98%），盘口失衡从 +0.0566 变为 -0.2196；BTC 点差从 0.02bp 涨到 26.43bp。
- 宏观触发后约 6 小时才进入级联。

⑥ **#8 Blocklens Dealer Hedge Flow**
- 用 Deribit 全量成交的 taker 方向重建每个期权的 dealer 库存：inv=Σ(taker 卖 − taker 买)。
- 自己用 Black-Scholes 在到期远期价上计算 gamma，**不用 Deribit 公布的 gamma**：其只保留 5 位小数，误差 5–50%。
- 输出净 GEX、zero gamma（BTC 常在 ±25–30% 外）、±5%/±10% 对冲流（放大还是抑制）。
- 无前视；数据缺口留空，不补零。

⑦ **#17 lynxflow**
- 7 道门槛下零个钱包存活。按资金费重算后，11 个榜上盈利的钱包变成净亏。
- 有统计显著 edge 的 16 个钱包（符号置换检验）全是交易 84–204 个币的机器人。
- 进场信号是分裂的：9/16 偏动量、7/16 偏均值回归，中位相关仅 +0.05。共同的 edge 在"非对称出场"。

⑧ **#20 HL 队列/鲸鱼产品**
- 按权益分 8 个规模队列、按全期 PnL 分 8 个表现队列；HyperTracker 明确写"描述性，非预测性"。
- Hyperdash 的仓位变化窗口为 15m–7d，多空按毛额分开显示。
- CryptoDataAPI 宣称先剔除做市地址再算方向净额，但没有公布任何结果，属于营销。
- Nansen 按已实现 PnL/ROI/胜率给钱包打标签，在开/平/改仓时告警，没有验证。
- vike 在归档里给出**按时点（point-in-time）的队列标签**，pnl_cohort 只用该小时之前的成交评级；并明确提示 API 历史模式有约 1 小时前视（`label_computed.lookahead: true`），应使用归档或 `label_causal`。

X（推特）上的补充：
- 检索 "hyperliquid whale/smart money backtest"、"liquidation heatmap/funding backtest out of sample" 两组关键词，结果绝大多数是营销帖，比如 79% 胜率之类，无一附随机对照。
- 少数有价值的线索，均【未核实】：
  - @DexiScan 称会给 HL 钱包"打分，包括失灵的那几周"：https://x.com/DexiScan/status/2100260941954711630
  - @winston_polaris 称流行信号大多通不过其验证，例如 ETF 流 44 个模式零存活：https://x.com/winston_polaris/status/2039759942987796747
  - Reddit 上有人抽样 4,000 个 HL 账户，称上月前 1% 下月为正的比例是 45.3%，低于活跃账户整体的 48.1%：https://www.reddit.com/r/hyperliquid1/comments/1wfg4xt/i_sampled_4000_hyperliquid_accounts_to_see_if/
- X 不能作为证据来源，只能当线索。

---

## 2. 最值得采用的 5 个方法（映射到我们的数据，并附随机基线验证方案）

先说现实约束（来自本机只读查询，时间均为 CST）：

| 数据 | 起止时间 | 规模 |
|---|---|---|
| 主市场持仓变化 `whale.db m_pos_hist` | 10-27 15:21 → 10-30 01:01 | 30.3 万行 |
| `m_marks`（含 funding） | 同上 | — |
| HL 清算 `hl_liq` | 从 10-28 起 | 2,474 条 |
| CEX 清算 `cex_liq`（OKX/Gate/Deribit/dYdX） | 从 10-24 起 | — |
| Coinalyze 1 分钟 OI / 清算 | 从 10-29 04:06 起 | 约 21 小时 |
| 深度 `shared/depth`（20 秒快照，HL/OKX/Binance 现货） | 从 10-27 起 | — |
| Deribit/OKX 期权成交 `hl.db opt_trades`（带 taker 方向） | 从 10-14 20:30 起 | 6.8 万笔 |
| 期权 OI 快照 `opt_oi` | 从 10-27 起 | — |
| 逐笔成交 `hl.db fills`（含买卖双方地址） | — | 只覆盖 xyz 市场，主市场 BTC/ETH/HYPE 没有逐笔地址成交 |

**结论：现在没有任何规则能被验证。** 有效样本量要按独立的天数计算，不是按事件条数。EdgeOrNot 两个币、每 4 小时检查一次，30 天只积累 105 个事件。所以下面每个方法都分两步：
1. 现在冻结规则，只记录、不推送（影子模式）；
2. 达到门槛后，一次性揭盲检验。

---

### 方法 1：波动/区间状态卡（不给方向）。优先级最高，证据最强

- **依据**：
  - 资金费极值对次日波幅有增量，对方向无效（EdgeOrNot #3）。
  - 近期已实现波动是最大的单一预测项（同上，+30.5）。
  - dealer 负 gamma 会放大波动（SqueezeMetrics #10、Atanasova #12，Glassnode/Blocklens 的方法 #8/#9）。
  - 反面证据见 #13。
- **映射到我们的数据**：
  - 已实现波动：用 `m_marks` 的 mark 计算 1h/4h/24h realized vol 和 high-low 区间，也可用 `shared/depth` 的 mid。
  - 资金费分位：`m_marks.funding`（HL）、`cex_fund`（OKX/Gate/Bitget 等）、Coinalyze。要做滚动 30/90 天分位；现在数据不够长，需要用公开历史回补（见方法 5）。
  - Dealer GEX：照 Blocklens 的做法，用 `opt_trades.direction`（taker 方向）累计 inv，用 `opt_oi` 的行权价、到期和 `und_px`，自己按 Black-Scholes 算 gamma。
    - **限制**：我们的成交从 10-14 才开始采集，10-14 之前上市的期权库存不全。处理办法二选一：只用 10-14 之后上市的到期合约，或者回补 Deribit 历史成交【未核实可用性】。
    - 回补之前，GEX 只能当"相对变化"看，并在卡片上标"库存不完整"。
    - 对比项：用 OI 和股票式符号约定算一个 GEX，只用来说明它与 taker 流版本的差异，不进入决策。
- **输出**：每 1 小时一张卡，按币。
  - "未来 24h 预期波幅分位：高/中/低"
  - "dealer gamma：放大/抑制，zero-gamma 价位，±5% 对冲流"
  - 写明 as_of、覆盖率，以及"非方向信号"。
- **随机基线验证（事先登记）**：
  - 目标：下一个 4h/24h 的 high-low 区间（取对数）在本币滚动分布中的排名。
  - 基准模型只用近期已实现波动；检验加入资金费分位、GEX 符号后的**增量**，用排名分或 Spearman。
  - 对照 1：把资金费/GEX 序列**按天整块打乱**（block shuffle，保留日内结构），1,000 次，看真实增量的分位。
  - 对照 2：在随机时刻抽样做同样的统计。
  - 推断：按天聚类的标准误（每天一个观测再平均），BH 校正所有"币 × 期限"组合。
  - 通过标准（自定，事先登记）：两段不重叠的样本外都显著（p<0.01），且方向一致。
  - 门槛：≥60 个独立交易日，每币 ≥200 个观测点。

### 方法 2：事后去杠杆确认卡（说明"发生了什么、通常持续多久"，不预测）

- **依据**：
  - Seuma #6：88% 的强平在 30 分钟内完成，并伴随相关性跳升、冲击成本上升、OI 下降。
  - Kaiko #7：深度 -98%、点差从 0.02bp 到 26.43bp。
  - "抄冲洗底"无效（EdgeOrNot #3）。
  - "压力 + 价格确认"是待验证的假设（Gate #18）。
- **映射到我们的数据**：
  - 清算爆发：按 10–30 分钟窗口把 `hl_liq`、`cex_liq`、Coinalyze `liq_1m` 的多/空清算 USD 加总，与滚动分位比较。
  - OI 降幅：`m_marks.oi_coin`、`cex_oi`、Coinalyze `oi_1m`。
  - 流动性撤离：`shared/depth` 中 ±1% 深度与 24h 中位数之比，以及点差。
- **输出**：
  - "去杠杆事件 进行中/结束：已清算 $X（多 Y%），OI -Z%，±1% 深度为常态的 W%。"
  - 附上历史同类事件在 30 分钟、4h 后的波幅分布（不是方向）。
- **随机基线验证**：
  - H1（波动）：事件后 4h 的已实现波动高于"同币、同时段（UTC 小时）、非事件日"的匹配对照。
  - H2（方向，预计为零结果）：Gate 式"去杠杆 + 收涨确认"事件后 4h/24h 的收益，对比两类对照：
    - **普通下跌对照**：价格跌幅相同但没有 OI 下降和清算的时刻（EdgeOrNot 的做法）；
    - **随机入场对照**。
  - 一律先按天平均，再算统计量；BH 校正；成本按 taker 费加滑点扣除。
  - 门槛：每个方向 ≥200 个事件，并跨至少 2 个市场状态。H2 若不通过，卡片永不显示方向。

### 方法 3：钱包 markout 打分 + 冻结队列 + 匹配安慰剂（替代"鲸鱼开仓推送"）

- **依据**：
  - Zhai #1 证明钱包信息含量可以持续（ρ=0.52），但有效期限 ≤30 秒。
  - EHL #2 表明大赢家进场在 1 天内都像抛硬币，持续性只在最顶部。
  - TheColony #16 和 lynxflow #17 表明排行榜 PnL 和胜率选出来的是波动和机器人。
  - CryptoDataAPI 和 vike（#20）提供了工程做法：先剔除做市地址、使用按时点的标签、按变化发信号。
- **映射到我们的数据**：
  - 主市场：`m_pos_hist` 每次 szi 变化（含 prev_szi、mark、ts）视为该地址的一次"决策"，用 `m_marks` 计算 5m/1h/4h/24h 带符号的 markout（bp），按名义加权。
  - xyz 市场：可用 `fills` 的 buyer/seller 计算真正的成交级 markout。
  - 剔除做市：日内买卖近乎平衡、仓位频繁翻转的地址（判定口径需自定并事先登记）。
- **流程**：
  1. 冻结 10 天评分窗 → 在下一个 10 天窗口检验排名持续性（Spearman，并用奇偶日拆半估计可靠性上限，照 Zhai 的做法）。
  2. 只有持续性显著时，才构造"最高 10% 队列的净仓位变化"。
  3. 生成 200 个按成交额和变化次数匹配的安慰剂队列，在同一网格上比较 4h/24h 的预测增量，计算 rank p=(1+#placebo≥real)/201。
  4. 同时检验 follow 和 fade 两个方向，并按市场状态（趋势/震荡、高/低波动）拆分。
- **预期**：分钟以上期限大概率不显著，这与 EHL 一致。即使如此，这套打分仍可用于两件事：
  - 鲸鱼卡片只展示"该地址历史 markout 分档"，不再展示"PnL 排名"；
  - 把 markout 分档作为后续研究的特征。
- **门槛**：评分窗和验证窗至少各 10 天，并在第 3 个窗口复现。现有数据从 10-27 开始，最早要到 11 月中下旬才能出第一版。

### 方法 4：期权到期窗口 + gamma 状态（时点事先已知，最适合事先登记）

- **依据**：
  - Weiss 等 #11：Deribit BTC 到期前后有日内反转，ATM OI 高且累计 gamma 为负时最强。
  - Blocklens #8 指出 BTC 的 zero gamma 常在 ±25–30% 外，所谓"传统翻转点"并不是真正的翻转。
- **映射到我们的数据**：
  - 每日 08:00 UTC（CST 16:00）的日到期，以及周五周/月/季到期。
  - 到期合约的 ATM OI 来自 `opt_oi`（`oi_usd`、`strike`、`und_px`），dealer gamma 符号来自方法 1。
  - BTC/ETH 使用 HL 和 OKX 的 mark 价格序列。
- **随机基线验证**：
  - 事件：周五和月度到期日的 CST 14:00–18:00 窗口。
  - 对照：同一星期几的非到期时段，以及随机抽取的同长度窗口。
  - 指标：窗口内反转幅度（例如前 2h 收益与后 2h 收益的乘积为负的比例和幅度）、已实现波动。
  - 条件拆分：ATM OI 分位高/低、GEX 为正/负。
  - 样本很少（每月约 4 个周五），要累积 ≥6 个月，或者用 Deribit 历史回补【未核实】。
  - 在此之前只做"日历提示卡"：今天 16:00 CST 到期，名义 $X，最大痛点价 Y。卡片标为描述性信息。

### 方法 5：统一验证协议与"安静"的呈现方式（所有方法的前提）

- **依据**：
  - EdgeOrNot #3：事先登记规则，shuffle 对照，两段样本外，要求 ≥200 个事件后才下结论，结果不论好坏都公布。
  - Zhai #1：冻结评分→拟合→评估的三段式流程，匹配安慰剂。
  - Blocklens/HyperTracker：在文档里明写"描述性，非信号"。
  - Giri-Aayush #21 和 Blocklens：缺口留空不补零，双时间戳，数据不完整时直接跳过。
- **落地**：
  1. `/workspace/research_advanced/prereg/<rule>.yaml` 写死以下内容，并用 git 记录登记时间：
     - 规则、阈值（用滚动分位，不用固定数值）、期限；
     - 对照组、通过标准、最小事件数、扣费口径。
  2. **影子模式**：规则只写入"拟推送账本"（ts、币、规则、特征快照、覆盖率），不发送任何消息。门槛满足后一次性揭盲，结果写成报告，通过与否都写。
  3. 推断：按天聚类或分块自助法（block bootstrap）。所有"规则 × 币 × 期限"统一做 BH-FDR。报告时写清总共尝试了多少个组合，防止事后挑选。
  4. 两段样本外：A 段（例如 11 月）调参，B 段（12 月）只评估一次；再用公开历史（data.binance.vision 静态归档（不是 fapi/api/eapi）【未核实是否允许使用】、HL 公开 S3 l2Book 归档、vike 归档、Blocklens GEX 历史）做第三段复现。
  5. 呈现方式：
     - 每币一张"状态卡"，按变化编辑同一条消息，不按事件刷屏；
     - 只在状态**翻转**时提醒，带冷却和复位；
     - 每张卡写 as_of、覆盖率、"该规则样本外表现：N 个事件，命中率 x% 对随机 y%"。

---

## 3. 应该停止做的事（对应 health.json 里现有的事件类型）

| 现在在做 | 为什么停 | 改成 |
|---|---|---|
| `whale_flow`：单个鲸鱼开平仓实时推送 | 大赢家进场 1 天内像抛硬币，人群跟价格不跟成交（EHL #2）。排行榜 PnL 的持续性 ρ=0.058（#16）。所有队列产品都自称"描述性"（#20） | 方法 3 的 markout 分档。只在状态卡里展示"高分档队列净变化"，并先通过安慰剂检验 |
| 按 PnL / 排行榜 / 胜率定义"聪明钱" | 选出来的是规模、波动和多币机器人（#16、#17）。标签有前视风险（vike 的 API 历史模式约 1 小时前视） | 按时点的 markout 打分、冻结队列、剔除做市 |
| `liq_cluster`：把最大清算簇当"磁吸目标" | 随机对照下未证明（EdgeOrNot 55.2%，p=0.165，可用漂移解释；industry_research.md 中 CoinGlass/Blocklens 的自测也是如此） | 只作为"路径上的仓位分布"背景，服务于方法 2 的严重度描述，不给目标价 |
| `cex_big_trade` 单笔大单、盘口失衡、深度骤撤作为方向信号 | OFI 和流动性空洞的效应 ≤10–30 秒（#14、#15）。我们深度是 20 秒快照，从数据上就做不了 | 深度只用于"流动性状态"（方法 2） |
| `cex_liq_big` 单笔清算逐条推送 | 单笔清算是事后信息、高噪声。级联 88% 在 30 分钟内完成，单笔不提供增量（#6） | 方法 2 的窗口聚合 + 滚动分位 + 冷却 |
| OI 飙升、OI+资金费、"杠杆冲洗"作为方向信号 | 计成本后全部不通过（#4、#5、#3） | 资金费只进入方法 1 的波幅预测 |
| 级联前"风险分 / 爆仓概率" | 没有任何单一事前标量能给严重度分级（#6） | 事后状态卡（方法 2） |
| 用股票式 call+/put− 约定或 Deribit 公布的 gamma 算 GEX | 加密市场符号假设错误（#9）；公布的 gamma 有舍入误差（#8） | taker 流库存 + 自算 BS gamma |
| 固定阈值（例如"≥$X 万就推"） | 不同币、不同市场状态差异巨大；成熟产品都用滚动分位并在复位后才再触发 | 滚动 30/90 天分位 + 冷却 + 复位 |
| 只报命中率、不报随机基线；按事件条数算样本 | 漂移和日内聚集会虚高结果（#3 的方向拆分、按天平均后结果反转） | 方法 5 的协议 |
| 未经验证就实时推送 | 你已反馈"基本不能用" | 影子账本，达到门槛后再上线 |

---

## 4. 未核实 / 局限

- SSRN 7546180（流动性空洞）原文打不开，内容来自搜索摘要。
- Weiss 等（FRL 2026）、Atanasova 等（FRL 2025）只读到摘要级信息，没看到全文表格。
- Saulius 的贝叶斯技能模型 https://saulius.io/blog/bayesian-hierarchical-model-trader-skill 、复制交易 "Screening beats ranking" 复现包 https://doi.org/10.5281/zenodo.23640388 均未打开【未核实】。
- 以下产品的告警有效性没有找到任何公开实测：Glassnode GEX、Hyperdash、Nansen、CryptoDataAPI、HyperTracker、Arkham、HypurrScan。本次未单独检索的有 Velo、Coinalyze 自身的告警逻辑、SpotGamma 加密版（SpotGamma 只看了 Gamma Flip 文档：https://support.spotgamma.com/hc/en-us/articles/15413261162387-Gamma-Flip ，其基于 SPX OI 和"做市商多 call 空 put"的假设，正是 #9 批评的那种）。
- Deribit/HL 历史回补的接口可用性未核实；本次没有调用任何 Binance fapi/api/eapi，也没有改动运行中的进程。
