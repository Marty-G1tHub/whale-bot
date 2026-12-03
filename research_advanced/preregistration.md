# 预注册 (Pre-registration) — Whale Bot 只记录研究管线 v1

- **冻结日期**: 2026-10-30 (CST, UTC+8)。冻结后本文件、参数与判定规则不得修改；任何修改 = 新版本 v2，且必须使用 v2 冻结日之后的新样本外期，旧期结果作废。
- **冻结校验**: `research_advanced/preregistration.sha256` 记录本文件与 `hl-unified/research/*.py` 的 sha256（冻结时刻）。
- **状态**: 全部为 shadow / log-only。不推送、不交易、不产生告警。`/workspace/tg-push/PAUSED` 保持存在。
- **数据原则**: 只用已采集的真实数据；缺失 = null，不前向填充、不插值；所有时间为 UTC 毫秒（报告时换算 CST）。
- **样本划分**:
  - 预热/开发期 (不参与任何判定): 数据起点 → **2026-10-31 00:00 UTC**
  - **OOS1**: 2026-10-31 00:00 UTC → **2026-12-01 00:00 UTC**（第 1 个分割日期）
  - **OOS2**: 2026-12-01 00:00 UTC → **2027-01-01 00:00 UTC**（第 2 个分割日期）
  - 若某假设在 OOS1+OOS2 结束时未达最低事件数, 判定为"样本不足, 无结论"; 可按**同一规则**继续累积到 OOS3 = 2027-01-01 → 2027-03-01 (预先声明, 不改任何参数)。

## 0. 通用定义

- 币种: 加密 BTC, ETH, HYPE, ZEC（资金费/去杠杆/盯市）; 期权 BTC, ETH（Deribit）; 价格档案另含 xyz:GOLD, xyz:SP500, xyz:XYZ100, xyz:CL（仅波动率）。
- **1 分钟价格条 (bar)**: 分钟 m = [m, m+60s) 内最后一个 HL mark（加密: whale.db `m_marks`; xyz: hl.db `marks`）。该分钟无观测 → bar 缺失（null）。
- **对数收益** r_m = ln(P_m / P_{m-1})，仅当相邻两个 bar 都存在。
- **已实现波动 RV_W** (窗口 W 小时, 结束于 t) = sqrt(Σ r_m²)（不年化）。**覆盖率** = 存在的 bar 数 / (W·60)；覆盖率 < 0.80 → RV = null。
- **区间 Range_W** = ln(max P / min P)，用窗口内 bar；覆盖率 < 0.80 → null。
- **前瞻窗口**: (t, t+W]；后视窗口: (t−W, t]。记录器只使用 ts ≤ t 的数据；结果变量只由 eval 事后计算。
- **分位数 (pctl)**: 当前值在同币种拖尾样本中的中位秩 = (#{x<v} + 0.5·#{x=v}) / n。

## 1. H1 — 资金费极端 → 下一 24h 区间（不预测方向）

- 记录器: `rs_volcard`（每小时整点）。
- 资金费: HL `m_marks.funding`（每小时费率, 小数）, 取 ≤t 最新一条且距 t ≤ 10 min, 否则 null。
- 历史样本: 每个整点的 HL funding（来自本记录器已写入的记录 + 回填）, 拖尾 30 天; 非 null 小时数 < 168 → pctl = null。
- **funding_extreme** = pctl ≥ 0.90 或 ≤ 0.10（pctl null → null，不计入）。
- **样本单元**: 每币种在 00/06/12/18 UTC 的整点（4 个/天/币）。
- **结果**: y = ln(Range_fwd24) − ln(Range_past24)（两者任一 null → 剔除）。
- **统计量**: Δ1 = mean(y | extreme) − mean(y | not extreme)，按币种合并。
- **随机/打乱基线**: 每币种把 extreme 标签序列按随机整天数 k∈[1, D−1] 做**循环平移**（保留自相关与发生率）, 2000 次, 双侧 p。
- **事件** = extreme 样本。

## 2. H2 / H2b — 事后去杠杆事件

- 记录器: `rs_delever`（每分钟, 延迟 10 min 处理以等待数据到齐; 这是**事后**事件日志, 不是实时信号）。
- **liq15(t)** = Σ 强平 USD, ts ∈ (t−15min, t]，来源 = cex_liq(OKX, Gate, Deribit, dYdX) + Coinalyze Binance liq_1m。HL 强平(hl_liq)确认延迟可达数小时, 只记录, 不进入触发。
- **覆盖**: 分钟 m 被覆盖 ⇔ whale.db `cex_oi` 在 [m−3min, m+1min] 有 OKX 行 且 Coinalyze snapshot 在 [m−3min, m+3min] 有 fetch。15 分钟窗口覆盖 < 12/15 → liq15 = null。
- **阈值**: P99 / P90 = 拖尾 7 天内（不含 t）所有覆盖分钟的 liq15 分位; 拖尾覆盖分钟 < 3 天(4320) → 阈值 null, 不产生事件。
- **OI 变化**: ΔOI15 = HL oi_coin·mark 在 t 与 t−15min 的相对变化（各取 ≤ 该时刻最新一条且 ≤3 min 旧）; 同时记录 Binance(Coinalyze oi_1m close) 与 OKX(cex_oi) 版本。
- **事件开始**: liq15 ≥ P99 且 ΔOI15_HL < 0（HL null 时用 Binance; 都 null → 不触发），且距上一事件结束 ≥ 60 min。
- **方向**: 多头强平占比 ≥ 0.60 → side=long; ≤ 0.40 → short; 否则 mixed。
- **事件结束**: liq15 < P90 连续 30 分钟。
- **H2 结果**: z = ln(RV_fwd4h(t0) / RV_ctrl)，RV_ctrl = 同币种、事件前 7 天、相同 UTC 小时-分钟起点、非事件窗口(距任何事件 ≥ 4h) 的 RV_fwd4h 中位数(≥3 个, 否则剔除)。
- **H2 基线**: 随机安慰剂时间 — 从同币种非事件分钟(距事件 ≥ 4h, 同 OOS 期)随机抽 n 个起点, 用同样公式计算 mean z, 2000 次; 双侧 p。
- **H2b (方向, 预期为 null)**: s = ln(P(t0+4h)/P(t0)) × (+1 if side=long, −1 if side=short; mixed 剔除)（正 = 均值回归）。
  - 基线 1 "单纯下跌": 非事件分钟中 15 分钟收益与事件同号、|r15| 落在事件 |r15| 同一五分位的时间点, 同样计算 s, 2000 次抽样。
  - 基线 2 随机时间: 同 H2 安慰剂。主检验用基线 1; 双侧 p。
- **事件** = 事件开始行。

## 3. H3 — 期权 08:00 UTC 到期窗口反转

- 记录器: `rs_gamma`（每 10 分钟, Deribit BTC/ETH）。
- **库存 (dealer inventory, 合约张数=标的币数)**: inv_i = Σ_{trades ≤ t} (taker sell amount − taker buy amount)（`opt_trades.direction` = taker 方向; 只用 Deribit, 因 OKX 成交是每轮最近 100 条, 可能缺失）。采集起点之前的成交未知 → 记录 `inv_coverage` = Σ|inv| / Σ OI。
- **Gamma**: 自算 Black-Scholes（r=0, 标的=最新 Deribit `opt_oi.und_px`），σ = 该合约 ≤t 且 24h 内最后一笔成交 IV；缺失则用同到期日 24h 内成交 IV 中位数；仍缺失 → 该合约不计入（记录未计入 OI 占比）。T = (到期日 08:00 UTC − t)/365d, T ≤ 0 剔除。
- gex_1pct = Σ inv·Γ(S)·S²/100（USD / 1% 波动）; **主版本只含到期 ≤ 30 天**, 全到期版本作稳健性。
- zero_gamma = P∈[0.5S, 1.5S] (0.5% 步长, sticky-strike) 上 GEX(P) 最接近 S 的变号点; 无变号 → null。
- hedge_flow(P) = −Σ inv·(Δ(P) − Δ(S))·P（USD; 正 = 做市商需买入）, P = S·(1±5%), S·(1±10%)；amplifying ⇔ hedge_flow·sign(P−S) > 0。
- 下个到期: 时间、expiring OI (USD), ATM OI (行权价 ±5% 内), max pain。
- **H3 样本**: 每个日到期 08:00 UTC (BTC, ETH)。条件: 07:50 UTC 快照的 ATM 到期 OI 在同币种拖尾 30 个到期中 ≥ 中位数 且 gex_1pct(≤30d) < 0。
- **结果**: 反转分 R = −sign(r_pre)·r_post, r_pre = ln(P(08:00)/P(04:00)), r_post = ln(P(12:00)/P(08:00))。
- **统计量**: mean R(条件样本)。**基线**: 同币种同 OOS 期内所有非 08:00 整点 h 的同构 R（h−4h, h, h+4h），随机抽 n 个, 2000 次; 双侧 p。
- 事件 = 条件样本。预计 2 个月 BTC+ETH 合计约 120 个日到期, 条件后更少 → **很可能需要 OOS3**。

## 4. H4 — GEX 符号 → 下一 4h 已实现波动

- 样本: BTC/ETH 每 4h 整点 (00,04,…,20 UTC) 的 rs_gamma 快照（≤30d 主版本）。
- y = ln(RV_fwd4h) − ln(RV_past4h)。Δ4 = mean(y | gex<0) − mean(y | gex>0)。
- 基线: 每币种对 gex 符号序列做循环整天平移, 2000 次, 双侧 p。事件 = gex<0 样本。

## 5. H5 — 钱包 post-fill markout 持续性

- 记录器: `rs_markout`, 自建 HL WebSocket `trades` 订阅 (BTC, ETH, HYPE, ZEC); 无 REST、无 WS post; 每条订阅/ping 经 lib/hlrate.py (ws 通道, 进程上限 20/min) 记账。
- taker 判定: HL trade `side`="B" → 买方(users[0])为 taker; "A" → 卖方(users[1])为 taker。【需核实】由记录器每小时的 tick test 统计自检（side=B 应多为上涨 tick）; 若 tick test 一致率 < 0.6, H5 作废需重新注册。
- markout_h (bp) = ±(P(t+h)/P(t) − 1)·1e4, + for taker buy; P(t+h) = 同币种 ≤ t+h 最后成交价; h ∈ {10s, 60s, 300s}; 若 [t, t+h] 内 WS 断开 → null。
- 每 UTC 小时、每 (coin, addr) 写聚合: taker n / notional / Σ notional·markout_h / 有效 notional_h; maker n / notional。
- **窗口**: 从 OOS1 起每 10 天一窗 (W1 = 10-31~11-10, W2 = 11-10~11-20, …)。合格钱包 = 该窗 taker ≥ 20 笔 且 taker notional ≥ $50k（四币合计）。
- **H5a** (每个 h ∈ {10s, 60s, 300s}): 相邻两窗都合格的钱包, Spearman ρ(markout_Wk, markout_Wk+1)（notional 加权均值）; 跨窗对取均值。基线: 在 activity 十分位(按 Wk taker notional)内打乱钱包对应关系, 2000 次; 单侧 p (ρ>0)。事件 = 合格钱包对数。
- **H5b** (h ∈ {10s, 60s}): Wk 中 markout 前 10% 的钱包在 Wk+1 的 notional 加权 markout 均值 vs 200 个 activity 匹配(同十分位)的随机安慰剂队列; 单侧 p。
- 已知局限: trades 流不标记强平/TWAP 子单, 无法剔除; 仅主流 4 币。

## 6. 多重检验与判定

- **检验族 (固定 10 个)**: H1, H2, H2b, H3, H4, H5a-10s, H5a-60s, H5a-300s, H5b-10s, H5b-60s。
- **校正**: Benjamini–Hochberg FDR, q = 0.05, 对 OOS1+OOS2 合并样本的 10 个 p 值统一校正（未达最低事件数的检验 p 记为 1）。
- **通过条件 (全部满足)**:
  1. 合并样本 BH 校正后显著 (q < 0.05);
  2. **最低事件数: 合并 ≥ 200, 且每个 OOS 期 ≥ 100**（H5: 合格钱包对数）;
  3. 效应在 OOS1 与 OOS2 中**同号**;
  4. 统计量用按天聚类的 block bootstrap (2000 次) 报 95% CI。
- 任何未通过的假设**不得**改参数后重测；只能写 v2 预注册并使用新数据。
- 即使通过, 也只允许做成"只记录卡片"的候选, 推送与否需 Marty 另行同意。

## 7. 预计时间表 (CST)

- 2026-11-20 后: H5 第一对窗口 (W1→W2) 可做首次诊断。
- 2026-12-01 08:00 CST (OOS1 结束): 首次有意义的中期评估 (仅 OOS1, 不判定通过)。
- 2027-01-01 08:00 CST (OOS2 结束) 后: 正式判定; H3 预计需 OOS3 (2027-03-01)。
- `eval.py` 可随时运行; 样本不足时明确输出"样本不足/无结论"。

## 8. 实现细节 (冻结前补充, 与代码一致; 2026-10-30)

- 价格 P(t) = 分钟 [t−60s, t) 的 bar；bar 来自 `research/data/bars_1m/`（rs_volcard 从 DB 归档, 因 DB 的 mark 表 7 天滚动删除）。
- RV 窗口 (t−W, t] 用分钟 bar [t−W, t)，收益只取窗口内相邻 bar 对。
- H1/H4 循环平移: 以 OOS 期起点为槽位 0, 整天步长平移标签, 越界取模; 平移后无标签的槽位剔除。
- H2 安慰剂/对照: 用该期全部非事件分钟(排除 [事件开始−4h, 事件结束+4h], 未结束事件按至今)作为抽样池, 按事件的币种构成抽样。H2b 五分位边界取该币种该期非事件分钟 |r15| 的分位。H2b/H3 的 p 值以基线均值为中心做双侧检验。
- H3 拖尾 30 个到期: 有效 ATM OI 记录 < 10 个 → 该到期不入样本。
- H5 窗口对归属: 按 Wk+1 的中点所在 OOS 期; 单个窗口对内合格且两窗 markout 均非 null 的钱包 < 10 → 该窗口对跳过。H5 的 95% CI 按窗口对内钱包重抽样(钱包为聚类单元), 其余检验按 UTC 日 block。H5b 统计量 = 前 10% 队列 Wk+1 加权 markout − 200 个安慰剂队列均值。
- 随机种子 20261030; 置换/自助 2000 次 (H5b 安慰剂队列 200 个)。
- 记录器停止/断线期间的数据 = null (rs_markout 未写出的半小时内聚合随进程退出丢失, 不补)。
