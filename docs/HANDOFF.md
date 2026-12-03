# HANDOFF.md — 零记忆完整交接手册

面向：Whale Bot 已被删除、没有任何聊天记忆、只拿到 `Marty-G1tHub/whale-bot` 仓库的新 Agent。读完本文应能接着此前的研究和未完成工作，而不是从头再踩一遍坑。

先读 [`../AGENTS.md`](../AGENTS.md) 的红线，再读本文，然后看 [`STATUS.md`](STATUS.md)。所有时间均为 Asia/Shanghai（UTC+8），除非另有标注。本文只收录有依据的事实；缺依据的标为交接记忆或待核实，不编造数字。

**未经 Marty 明确批准，保持 `FROZEN` 与 `tg-push/PAUSED`，不要启动任何采集、研究、watchdog、看板或 TG 推送进程。**

---

## 1. 项目定位与核心原则

Whale Bot 追踪 Hyperliquid 上的大户持仓、清算价位、调仓动向以及加密衍生品资金流。早期主视图原型（`hl-probe/hl_probe.py`）按 Mega Probe 风格做覆盖率与持仓展示。2026-10-29，原 Quant Bot（`/workspace/quant-bot/fusion`）的盘口深度、cascade、event_study、Binance 历史与 Coinalyze 采集并入本仓库 `quant/`，成为统一项目。分工不变：**Quant 只写告警候选，Whale（`tg-push` + `hl-probe` 告警进程）是唯一 Telegram 出口。**

**第一原则：零幻觉，数据真实性与稳定性优先。** 每个数字必须可溯源，并标明采样范围、覆盖率或时间口径。缺失就写 null，不补 0、不插值、不把估算写成实测。未核实的事项标 TODO 或【未核实】。

**产品原则（Marty 的长期要求，必须遵守）：**

- 不要闭门造车。改告警、卡片或推送规则前，先调研成熟产品的做法（已有调研见第 3 节）。
- 告警价位必须是**日内现实可达**的，否则对交易没有用。远档可以给合计，不要当成目标价推送。
- 不要把可逆的运维问题甩给 Marty。能自己诊断和修复的先做；但**删除数据、对外发消息、改推送规则、花钱**之前必须先请示。

GitHub 仓库是 private：`https://github.com/Marty-G1tHub/whale-bot`。本机工作根目录是 `/workspace/whale-bot/`。Cursor GitHub App 若尚未被授权访问该私有仓，MCP 会读不到，需 Marty 在 GitHub App 安装里勾选本仓库。

---

## 2. 已验证决策与踩坑避雷

### 2.1 固定 8 个标的，不擅自扩充

- crypto：`BTC`、`ETH`、`HYPE`、`ZEC`（除 BTC/ETH 外，按当时 24h 成交量取 Top-2；不要自行换成“今天更热”的币）。
- xyz：`GOLD`、`SP500`、`XYZ100`、`CL`（代码里常写作 `xyz:GOLD` 等）。

口径是“贪多嚼不烂”。采集、cascade、price_move、研究管线都按这 8 个跑。不要在未请示的情况下加币、加市场。

### 2.2 xyz 开盘保护

每个 xyz 市场重开后的前 **2 小时**，相关告警只记录、不推送。crypto 不受影响。

依据与实现说明见 `quant/PRICE_MOVE_CALIBRATION.md` §14（2026-10-29 上线，Marty 当日 10:57 CST 批准）：重开时刻 R = 18:00 America/New_York（周日每周重开；周一至周四为 17:00–18:00 ET 日维护之后的每日重开）。bar 收盘落在 `[R, R+120 分钟)` 的 price_move 仍写入 `alerts.jsonl`，但带 `push_suppressed:"reopen_guard"`，fusion_alerts 只记录不推 TG。CST 换算用 zoneinfo：EDT 期间为 06:00–08:00 CST，2026-11-01 美国夏令时结束后为 07:00–09:00 CST。HL xyz 是 24/7 成交、K 线没有缺口，不能靠缺口检测重开。

### 2.3 Telegram 推送现状

- 推送 bot 已切换为 **`@martyswhalebot`**（2026-10-29 11:07，见 `docs/PROCESSES.md`、`tg-push/README.md`）。合约是只推图片（`push_photo_tg.py` 的 sendPhoto）；`push_card_tg.py` 已废弃。
- 旧 bot 已退役。`tg-push/README.md` 记载：切换前旧 token 已失效（getMe 返回 401），不能再用它调 API。交接要求同时记载：此前已发出的历史消息（共 47 条）已删除；不要尝试用仓库或失效 token 再删、再发。
- **2026-10-30 00:58**，因旧推送实用性不足，Marty 要求暂停所有实推、改为累计数据做研究。证据文件 `tg-push/PAUSED`。`hl-probe/alerts_config.json` 中 `push.enabled=false`，`fusion_alerts_config.json` 中 `live=false`（`price_live` 仍为 true，只表示价格异动逻辑在配置里开着，并不等于会实推）。`_paused_note` 写明恢复需要 Marty 同意并删除 `PAUSED`。
- 恢复实推必须有 Marty 的明确批准。不要因为“看起来配置可以工作”就删 `PAUSED` 或改 `live`。

配置模板（仅占位符，无真实密钥）在 [`../tg-push/secrets.example.json`](../tg-push/secrets.example.json)。真实文件是 `tg-push/secrets/telegram.json`（目录 700、文件 600，**不入库、不读取、不打印**）。

### 2.4 HL 429 限速：根因与 r5 修复

官方 REST 上限约 **1200 权重/分钟/IP**。较早的配置把 REST 与 WS post 分成两个通道，各记 900，等于假设它们不共用额度。`run/hlrate_config.json` 的 r5 说明（2026-10-29 21 时左右）记录：实测 REST + WS post **叠加约 1300/min 就会触发 429**。

现行方案：增加合并上限 **`total=1000`**（约留 17% 余量）。进程上限为 collector 560、depth 160，另加 research `rs_markout` 20（见同文件与 `docs/OPS.md` §10）。不要再把 REST 900 和 WS 900 当成互不相关的两个预算去“加满”。限速实现在 `lib/hlrate.py`，配置热加载。解冻后应以该配置为准，并用日志核对 429 是否仍为零；本仓库没有另存一份独立的“重启后 0 次 429”验收报告。

### 2.5 Binance 451 与数据源分工

本机访问 Binance 实时 **fapi / api / dapi**（合约与部分主 API）返回 **HTTP 451**。`docs/history/QUANT_HANDOFF_2026-10-29.md` 还记载：在当时用过的美国 VPS（包括走 WARP）上同样是 451；按币安条款还要看用户所在地区，**不要用换 VPS 或代理去绕过**。Bybit 曾测得 HTTP 403，同样不绕过。

可用的官方公开端点：

- `https://data-api.binance.vision`：现货 depth 镜像（不是永续合约盘口）
- `https://data.binance.vision`：日度期货历史归档（`fetch_binance_hist.py`，校验 checksum）

实时合约衍生品数据改走 **Coinalyze**。采集器是 `quant/coinalyze_collector.py`，密钥约定在仓外 `/workspace/shared/secrets/coinalyze.env`（一行 `COINALYZE_API_KEY=`，权限 600）。不要把 key 写进日志或本仓库。输出约定在 `/workspace/shared/coinalyze/`。

### 2.6 不要把 Whale Bot 迁到现有 DV 代理 VPS

Marty 已确认的评估结论（此前只在项目交接记忆里，仓库中原先没有独立评估文档，现写入本稿）：他的 **DV VPS 大约 961 MB RAM、单 IP**，优先承载代理出口，**不适合再迁入 Whale Bot**。若将来重新评估部署位置，应使用**独立的约 2 GB 内存 VPS**，或先给专用机器升级内存，且**不可影响代理业务**。本仓库的采集、SQLite 与看板默认仍放在原工作环境的 `/workspace/whale-bot/`，不要擅自改到那台代理 VPS 上。

---

## 3. 研究与审计成果索引

以下路径均已纳入 Git。原始大文件（json/jsonl/db/png）按 `.gitignore` 排除，结论以这些文档为准。摘要全部从仓库内原文提炼。

### 3.1 行业成熟产品调研

路径：[`../audits/alert_dist_audit/industry_research.md`](../audits/alert_dist_audit/industry_research.md)  
时间：2026-10-29 17:35–18:10 CST。规则：只引用当时实际打开过的页面。

核心结论：

- 成熟产品不会把所有清算价都推出来，先划距现价的窗口再挑价位（例如 CoinGlass 关键位默认 ±2%，CryptoKeyhole 只展示 5% 以内）。
- 打开过的文档里，没有一家把“加权平均爆仓价”当关键位。常见做法是分桶、从现价向外的累计曲线、每侧有间距的前 N 个峰。
- 告警阈值按市场分档并对照自身历史基线，不用全市场统一固定百分比。按日波幅/ATR 缩放是我们自己的延伸，不是已核实的行业标准。
- “最大的 / 最远的簇”不是好的日内目标。Blocklens、CoinGlass 的回测都显示命中主要取决于距离，簇更像是触及后会加速，而不是把价格吸过去。
- Hyperliquid 真实持仓应扫全量地址，并以覆盖率为发布门槛；只看大户会系统性地把清算位推远。
- 实际持仓与模型估算必须分开标注。

这些结论直接支撑“价位必须日内可达”和后来的卡片修正方向。

### 3.2 告警价位距离审计

目录：[`../audits/alert_dist_audit/`](../audits/alert_dist_audit/)  
主要结论文本：

- [`summary.txt`](../audits/alert_dist_audit/summary.txt) — 历史推送里被引用价位距现价的分布
- [`replay_r4.txt`](../audits/alert_dist_audit/replay_r4.txt) — r4 规则在 2026-10-27 18:07–10-29 18:07 CST 的回放
- [`stage/ALERTS.md`](../audits/alert_dist_audit/stage/ALERTS.md) — 候选文件约定（`cascade_risk` / `local_over_bin`）
- 脚本与 stage 副本已入库；蜡烛图、OCR、levels 等原始 JSON 以及 `samples/` 截图未入库（体积与运行数据）

`summary.txt` 要点（全部已引用价位）：cascade 中位距离 5.00%、4h 命中 0/53；“平均爆仓”一类中位距离约 22–25%，4h/24h 命中为 0。“最近爆仓 / 均价 / 筹码峰”近得多。若只看每条推送的最近清算类价位，flow/liq/digest 多数在约 1% 附近，cascade 仍约 4.50% 且 ≤1 倍日波幅的比例为 0。按币看，GOLD 在“最近清算类价位”上 ≤1 倍日波幅的比例为 0，4h/24h 命中也是 0；HYPE 也偏远、命中为 0。

`replay_r4.txt` 要点：用新规则后，被引用的参考价位全部落到 ≤1 倍日波幅（旧渲染快照 20/48 = 42%，新渲染 18/18 = 100%，超过 1 倍的只给合计）。清算逼近类：新规则推送条数增加，但“全部 ≤1x”并不自动变成高命中（合计 hit4h 约 21%）。cascade_risk：旧规则 88 次推送里关键位 ≤1x 仅 1/88，hit4h 约 1%；新规则只在 1x 内候选里推了 12 条，hit4h 1/10（10%）。**修正方案已回放，但按该方案改卡片/推送并上线的工作在冻结前仍未完成**（见第 4 节 `revised-impl`）。

### 3.3 黄金清算档位稀疏诊断

路径：[`../audits/gold_liq_diag/an.py`](../audits/gold_liq_diag/an.py)

这是只读诊断脚本：从 `hl.db` 取 `xyz:GOLD` 的 mark 与 `pos_now`，把清算价分成 null / nonpos / wrongside / far>60% / ok，再按 10 点（price points）分箱和累计距离统计。脚本里仍写着旧绝对路径 `/workspace/hl-probe`，解冻后重跑需单独授权或先修路径。当时的结果快照 `rows.json`（约 500 KB）按数据文件规则未入库，仓库里**没有单独的结论 markdown**。

与第 3.2 节交叉：距离审计里 GOLD 的“最近清算类价位”在当时样本中全部超出 1 倍日波幅，4h/24h 命中为 0，说明黄金档位相对日波幅偏远/偏稀。诊断已经做了，**改卡片须等 Marty 确认**（`gold-sparse`）。不要在没有批准的情况下改生产渲染。

### 3.4 价格异动校准

路径：[`../quant/PRICE_MOVE_CALIBRATION.md`](../quant/PRICE_MOVE_CALIBRATION.md)  
复现脚本：`quant/run_calibration.py`、`quant/run_crosscheck.py`、`quant/backtest_frozen.py`；结果 JSON 在 `quant/data/`（未入库）。

Marty 于 2026-10-29 选定方案 **A**，冻结在 `quant/price_move.py`（`FROZEN_ON="2026-10-29"`，`FROZEN_PROFILE="A (calib_today3 LATE)"`），实盘为 `price_move_live.py`。要点：

- crypto：z_strong 三个窗口均为 6.0，允许 ≥2 币同向的 15m 同步路径；floor_k **2.5**（报告提醒：§12.2 表格曾误写 2.0，冻结的是代码值 2.5）。
- xyz：只用 5m 窗口、z_strong 5.5，关闭 15/30m 与同步路径。
- 回测（报告 §13）：OKX 30.01 天约 5.80 条/天（crypto 4.46，GOLD 1.33）。阈值由 10-27 单日行情反推，过拟合风险已写明；SP500/XYZ100/CL 沿用 GOLD 的 xyz 参数，未单独校准。
- 之后上线的 reopen guard 见 §14 / 本文 2.2。不要在未批准时改冻结参数。

### 3.5 高级研究管线预注册与报告

- 调研报告：[`../research_advanced/report.md`](../research_advanced/report.md)（2026-10-30）。一句话结论：**在分钟到小时级别，方向几乎预测不了，波动和区间可以部分预测。** 鲸鱼开仓 1 天内择时接近抛硬币；资金费极值更能说明波动大小而不是方向；清算“磁吸”在随机对照下尚未被证明。报告建议把数据呈现为状态和背景，不当买卖信号，并事先登记规则、公布随机对照。第 3 节明确建议停止把 `whale_flow`、最大清算簇、单笔大单等当成方向信号。
- 预注册（**冻结证据，禁止修改**）：[`../research_advanced/preregistration.md`](../research_advanced/preregistration.md) 与 [`../research_advanced/preregistration.sha256`](../research_advanced/preregistration.sha256)，冻结日 2026-10-30。改参数等于新版本 v2，且必须换新的样本外期。
- 样本外切分（以预注册原文为准，UTC）：**OOS1** = 2026-10-31 00:00 UTC → 2026-12-01 00:00 UTC；**OOS2** = 2026-12-01 00:00 UTC → 2027-01-01 00:00 UTC。中期评估窗口原定为 **2026-12-01 08:00 CST**（只看 OOS1，不判定通过）；正式判定在 OOS2 结束之后。
- 实现与操作说明：[`../research/README.md`](../research/README.md)。管线只记录、不推送、不交易：volcard / delever / gamma / markout。评估脚本是 [`../research/eval.py`](../research/eval.py)。
- 项目在 **2026-11-05** 已整仓冻结，早于预注册的中期评估日，因此 **`research/eval.py` 的正式中期评估尚未执行**。解冻前不要为了“跑一下评估”而启动研究进程；若将来只做离线只读评估，也须先经 Marty 批准，并尊重预注册（样本不足时应输出“样本不足/无结论”，不得改阈值）。

### 3.6 目录改名与 Phase-B

- [`../migration/2026-11-07/MIGRATION.md`](../migration/2026-11-07/MIGRATION.md)：2026-11-07 将工作树从 `/workspace/hl-unified` 改名为 `/workspace/whale-bot`，冻结证据原样保留。哈希与校验文本在同目录。
- [`../migration/2026-11-07/phaseB/PLAN.md`](../migration/2026-11-07/phaseB/PLAN.md)：路径参数化改动清单。B0–B2 类准备工作与 bash 引导已规划；**B3–B7（research/quant、hl-probe、tg-push、tests、audits 的业务路径改造）仍暂停**，无新批准不要继续。统一路径入口是 `lib/paths.py` / `lib/paths.sh`。
- 改名后仍残留的旧绝对路径清单见第 4 节与 `AGENTS.md`，不要顺手改业务 Python。

其它仍建议保留在索引里的文档：`docs/SCHEMA.md`（字段与 stale 口径）、`docs/OPS.md`（运维，须结合冻结状态）、`docs/history/QUANT_HANDOFF_2026-10-29.md`（Quant 迁入细节，账号已脱敏）、`tg-push/docs/TG-PUSH-CONTRACT.md`、`tg-push/docs/telegram-bot-notes.md`。

---

## 4. 冻结前未完成事项（待解冻后按优先级续接）

解冻不等于自动恢复推送。下面每项都要先向 Marty 确认范围，再改代码或上线。

| 优先级线索 | 项 | 状态（以仓库内证据为准） |
|---|---|---|
| 高 | `crypto-stale`：加密币 mark / coverage 过期故障 | `docs/SCHEMA.md`、`docs/MIGRATION.md` 已记录不一致：`wevents.coverage_file` 用 `age_s > 900` 置 `stale=true`，约定（含 FUSION_PLAN）为 **600s**。标记价过期（文档中为 >120s）时该币快照本轮不重写，index 标 stale。修复须统一口径并验证看板/告警不再使用过期 mark/coverage。 |
| 高 | `revised-impl`：按修正方案改卡片/推送 | 行业调研 + 距离审计 + r4 回放已经给出方案（近档、≤1x 日波幅、远档只报合计、cascade 不再追最远档）。回放已做，**生产卡片/推送按该方案上线前还要再做重放验证**，且须在推送仍暂停或经批准的前提下进行。 |
| 中 | `gold-sparse`：黄金清算档位稀疏 | 诊断脚本已有，距离审计也显示 GOLD 近档在当时样本里达不到 1 倍日波幅。改卡片须 Marty 确认。 |
| 中 | `fusion-alerts`：融合告警消费者转实推 | 消费者代码在 `hl-probe/fusion_alerts.py`。当前 `live=false`，且存在 `PAUSED`。`alerts/README.md` 仍记载 cascade_risk 的推送路径、`local_over_bin` 只记录。冻结前的待办是：dry-run 之后，等**第一条真实 `cascade_risk` 验证通过**再考虑转实推。即使解冻采集，也不得擅自打开实推。 |
| 中 | 旧绝对路径替换 | 见下方清单。属 Phase-B B3–B7 范围，需单独授权。 |
| 中 | Phase-B B3–B7 | 见 `migration/2026-11-07/phaseB/PLAN.md`。不要在未批准时改业务 Python。 |
| 视窗口 | `research/eval.py` 样本外评估 | 预注册中期评估日为 2026-12-01；因 11-05 冻结尚未执行。跑评估不得修改预注册文件或参数。 |

业务 Python / 配置中残留的旧绝对路径（改名时未获准一并修改；**`research_advanced/preregistration.md` 里即使有旧路径也禁止改**）：

残留 `/workspace/hl-probe`：

- `hl-probe/cryptoview.py`、`hl-probe/db.py`、`hl-probe/wcommon.py`、`hl-probe/tests/test_r4_reach.py`、`hl-probe/probe_opt/db.v1.py`
- `quant/cascade.py`、`quant/event_study.py`、`quant/tests/test_reopen_guard.py`
- `research/common.py`
- 审计副本：`audits/alert_dist_audit/` 下若干脚本（`analyze.py`、`ocr.py`、`replay*.py`、`stage/` 等），以及 `audits/gold_liq_diag/an.py`

残留 `/workspace/tg-push`：

- `tg-push/push_card_tg.py`、`tg-push/push_photo_tg.py`
- `hl-probe/fusion_alerts.py`、`hl-probe/alerts_config.json`、`hl-probe/fusion_alerts_config.json`
- 审计副本：`audits/alert_dist_audit/stage/alerts.py`、`alerts.base.py`、`fusion_alerts.py`

路径入口已经是 `lib/paths.py`（由 `__file__` 推导仓库根）。新代码应走它，而不是再写死绝对路径。

---

## 5. 从零冷启动 / 解冻恢复清单

**在 Marty 明确下令解冻之前，两种场景都只许读代码和文档，不许启动进程，不许删除 `FROZEN` 或 `PAUSED`。**

### 场景 A：同机，`/workspace/whale-bot/` 还在

这是原来的工作树。历史数据在宿主机共享盘上，**不会因为删除某个 Agent 或聊天记忆而消失**（但也不会进入 Git）：

- 数据库：`hl-probe/data/hl.db`、`hl-probe/data/whale.db` 及其 WAL/SHM（盘点时合计约 2.4 GiB 量级，整树约 3 GiB）
- 研究与量化数据：`research/data/`、`quant/data/`
- 告警截图与其它运行态：`hl-probe/alerts_out/`、`levels_log/`、各类 `*_state.json`
- 本地密钥：`tg-push/secrets/telegram.json`（若目录还在；权限应为 700/600）
- 仓外共享产物与 Coinalyze 密钥：`/workspace/shared/`（本仓库不包含）

建议步骤（仍须先得到解冻批准）：

1. 确认自己在 `/workspace/whale-bot/`，不要在 `/workspace` 根目录建 venv 或临时文件。
2. 按 `tools/rebuild_venvs.sh` 的口径重建环境（脚本会 walk-up 找 `lib/paths.sh`）。根目录 `.venv`：用 `requirements.lock.txt`（pytest / numpy / pandas / websockets 等）。`hl-probe/.venv`：另装 fastapi、uvicorn、requests、websockets、pillow、numpy（看板与截图依赖；**不在**根 lock 文件里）。冻结期间不要顺带执行 `boot.sh` / `watchdog.sh` / `start_all.sh`。
3. 只读检查：`bash -n` 对脚本、`python -m py_compile` 对改过的模块；Quant 单测在 `quant/tests/`（需要根 `.venv`）。不要为了测通而拉起采集。
4. 解冻范围要写清楚：只恢复采集/研究，还是连推送一起恢复。后者还必须处理 `PAUSED` 与 `live`/`push.enabled`，且需单独批准。
5. 限速沿用 `run/hlrate_config.json` 的 r5 总上限，避免再次 429。

### 场景 B：全新机器，或只有 GitHub clone

```bash
git clone https://github.com/Marty-G1tHub/whale-bot.git
cd whale-bot
# 虚拟环境建在仓库内，不要建到仓库外面的任意“工作区根”
```

然后：

1. 用 `requirements.lock.txt` 建根 `.venv`。若要跑看板，再按上面为 `hl-probe` 建独立 `.venv`。
2. **历史离线数据库和 jsonl 不会随 Git 迁移。** clone 之后是空的数据目录。没有 `hl.db` / `whale.db` / `research/data` / `quant/data` / `/workspace/shared`，就不能复现当时的审计数字，只能从零采集（须经批准）或另行取得数据备份。
3. Telegram：复制 [`../tg-push/secrets.example.json`](../tg-push/secrets.example.json) 为 `tg-push/secrets/telegram.json`，填入 Marty 提供的占位符以外的真实值（由 Marty 交付，Agent 不要打印）。目录 `chmod 700`，文件 `chmod 600`。本仓库不包含真实 token 或 chat_id。
4. Coinalyze：在机器上准备 `/workspace/shared/secrets/coinalyze.env`（或解冻方案里指定的等价路径），不要把密钥提交进 Git。
5. 初始化空库、空共享目录后再考虑启动采集。不要指望 clone 下来就能看到旧仓位或旧告警图。
6. 同样：在明确授权前保持 `FROZEN` 与 `tg-push/PAUSED`。

### 未入库但必须知道位置的资产

| 资产 | 典型位置 | 为何不在 Git |
|---|---|---|
| 约 3 GiB 历史树中的数据库 | `hl-probe/data/hl.db`、`whale.db` 及 WAL | 体积与运行数据 |
| 研究/量化原始数据 | `research/data/*.jsonl`、`quant/data/`（含 `binance_hist`、校准 JSON） | 同上 |
| 告警截图、levels 日志、`lb.json` / `snaps.json` | `hl-probe/alerts_out/`、`levels_log/` 等 | 体积与运行数据 |
| 地址池与会话 | `hl-probe/ws_users.json`、`addr_pool.json`、`tg-push/state/` | 隐私/运行态 |
| Telegram / Coinalyze 密钥 | `tg-push/secrets/`、`/workspace/shared/secrets/coinalyze.env` | 安全 |
| 黄金诊断快照 | `audits/gold_liq_diag/rows.json` | 原始仓位快照 |
| 部分改名校验 CSV | `migration/2026-11-07/rename/*.csv`（被 `*.csv` 规则排除） | 与数据文件规则一并排除；同目录的 `.sha256` / `.txt` 已入库 |

---

## 6. 文档地图（读完交接后去哪里）

| 文件 | 用途 |
|---|---|
| [`../AGENTS.md`](../AGENTS.md) | 红线、模块地图、MCP/git 迭代规范 |
| 本文件 | 完整交接与研究成果 |
| [`STATUS.md`](STATUS.md) | 时间线与当前冻结状态 |
| [`PROCESSES.md`](PROCESSES.md) | 2026-10-29/30 进程快照，不是启动清单 |
| [`SCHEMA.md`](SCHEMA.md) | 共享产物字段、stale 口径 |
| [`OPS.md`](OPS.md) | 解冻后的 Quant 运维步骤 |
| [`../README.md`](../README.md) | 仓库简介与目录速览 |
