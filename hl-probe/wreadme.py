TEXT = r"""# Whale Bot 数据输出 (/workspace/shared/whale/)

只读分析数据, **不开仓、不下单、不使用任何交易密钥**。所有 CEX 接口均为公开免密钥端点。
时间一律 UTC 毫秒时间戳 (ts / fill_ts / observed_ts / collected_ts)。

## 文件
| 文件 | 说明 |
|---|---|
| events.jsonl | 事件流, 每行一个 JSON, 仅追加。文件顺序 = 导出顺序, 事件的 `ts` 可能早于前一行(例如 whale_flow 用成交时间), 下游请按 `collected_ts` 或行号做游标, 不要假定 ts 单调。 |
| health.json | 每 ~10s 刷新。各采集器 status(ok/stale/down)、最后成功年龄、连续错误数、被屏蔽源、被抑制事件原因。**stale/down 的源不产生事件, 也不会用旧值补**。 |
| coverage.json | **文件**每 ~30s 重写一次, 但**每币的覆盖率数据本身约每 300s 才更新一次**(见各币 `ts`/`age_s`): 主市场 4 币来自 whale.db m_cov, 实测相邻两次间隔 300.2~300.6s(最近 8 次, 四币同一时刻写入); xyz 币来自 hl.db cov, 实测间隔中位 300.0s, 偶有 ~580s(漏一轮)。因此 `age_s` 在 0~300s 间波动属正常, 超过 ~600s 才应视为异常。Quant 实测的 "3~5 分钟" 与此一致; 本文件早先写的 "~30s" 是误写(那是文件重写频率, 不是数据刷新频率)。这是对已有记录的观测, 非官方保证, 间隔可能随采集器调整而变。 |
| positions/ | 每币完整持仓样本快照(见下文 "持仓快照"): `<coin>.json`(`:`→`_`, 如 xyz_GOLD.json) + `latest_index.json`, 每 60s 重写。 |
| flow_windows.json | 每 60s 重写(`wflow.py`)。每币 5m/15m/30m 滚动窗口的大户持仓增减拆分与净流向, 见下文 "流向窗口 flow_windows"。 |
| README.md | 本文件 (每次导出器启动时重写)。 |

## 事件通用字段
`ts` 事件时间 · `coin` HL 币名(xyz:GOLD / BTC)或 CEX 基础币(XAU/BTC) · `base` 统一基础币(xyz:GOLD→XAU) · `venue` · `kind` · `px` · `dist_pct`=(px-ref_px)/ref_px*100,
ref_px 为该事件对应交易所**自己的当前标记价**(HL 事件=HL mark; CEX 事件暂用 HL 同币标记价近似, 见 `ref_px_src`, 对 XAU 为 xyz:GOLD, 与交易所价存在基差)·
`usd` · `side`(`long`|`short`=**持仓方向**) · `action`(仅流向事件 `add`|`cut`, 其余为 null) · `source`(交易所+端点) · `collected_ts`(导出时间) ·
`sample_n`(参与聚合的仓位/成交笔数) · `coverage`(HL: 见下; CEX: 源状态与未接入交易所清单; 无则 null) · `stale`(恒 false; 源 stale 时不产生事件) · `side_basis`(side 的依据) · `threshold_usd`(该事件的生成阈值)。
**缺失的清算价一律为 null, 不会写 0**; 无效清算价(多头清算价≥现价、距离>60% 等, 与 compute.py 同规则)也置 null。

## kind
- `liq_cluster` (HL, xyz:GOLD / xyz:SP500 / xyz:XYZ100 / xyz:CL / BTC / ETH / HYPE / ZEC; 2026-10-29 起去掉 SOL): 样本内大户清算价按约 0.5% 现价分档、相邻档合并成簇(±10% 现价内)。`usd`=簇内持仓名义(按当前标记价), `px`=按名义加权的清算价, `side`=簇内持仓方向。
  变化触发: 同一簇每 15 分钟最多复述一次, 名义变化 ≥25% 立即更新。簇只代表**我们采样到的地址**, 不是全市场。
  **【liq_cluster 权威字段集 (当前/最终口径, 以最新行为准)】** 通用字段同上, 另有:
  `ref_px`(HL 标记价) · `ref_px_ts` · `lo`/`hi`(簇价格区间) · `n_positions`(簇内仓位数) · `bin_width`(档宽, 价格单位) · `side_sample_usd`/`side_sample_addrs`(该方向全部样本名义/地址数, 不止簇内) ·
  `liq_null_share`(float: 该方向样本中清算价缺失/无效的**名义**占比) · `pos_age_p50_s` · `coverage`(对象或 null, 见下) · `threshold_usd` · `collected_ts` · `stale`(恒 false) · `depth_status` · `depth_venue` · `depth_peak_bin`。
  - `coverage` = {`side_cov`(该方向单边覆盖率), `sample_addrs_side`, `sample_usd_side`, `oi_usd`, `n_polled`, `n_pool`, `cov_ts`, `cov_age_s`} 或 **null**(取不到覆盖率快照时, 如主市场 m_cov 第一轮写出前; 实测只出现在 events.jsonl 最早的 42 行内, 不是补 0)。
  - `depth_status`: `ok`(深度文件可用且新鲜) | `no_file`(shared/depth/latest/<coin>.json 不存在/未覆盖) | (实测仅出现这两种; 若将来出现其它取值, 一律按"非 ok"处理)。**非 ok 时 depth_peak_bin 为 null**。`depth_status=ok` 也可能 `depth_peak_bin=null`(峰值档不在深度覆盖范围内, 实测较常见)。
  - `depth_venue`: 固定 `"hyperliquid"`(深度读 HL 记录; 未读时 null/缺失)。
  - `depth_peak_bin`: null 或对象 {`k`(档序号), `center_px`, `q`(`exact`|`bounds`), `liq_usd`(该档清算名义, 采样地址), `depth_usd`(exact 时的挂单深度, bounds 时 null), `depth_lo`/`depth_hi`(bounds 的深度上下界), `liq_to_depth`(exact 比值; bounds 时 null), `liq_to_depth_min`/`liq_to_depth_max`(bounds 区间; 上界可为 null=深度下界为 0, 不插值)}。簇内清算名义最大的 0.5% 档; 多头簇看 bid, 空头簇看 ask; 读 shared/depth/latest/<coin>.json 的 hyperliquid 记录, 须 ok 且 stale=false 且 ≤120s。
  **全部键的并集** (当前 events.jsonl 中 liq_cluster 实测, 按首次出现): ts, coin, base, venue, kind, px, dist_pct, usd, side, action(恒 null), source, ref_px, ref_px_ts, side_basis, lo, hi, sample_n, n_positions, coverage, side_sample_usd, side_sample_addrs, liq_null_share, pos_age_p50_s, bin_width, threshold_usd, depth_status, depth_usd_same_bin\*, depth_center_px\*, liq_to_depth\*, collected_ts, stale, depth_venue, depth_peak_bin  (\* = 仅旧版行有, 已废弃)。
  **【schema 演进 / 早期行差异 — 消费者必须容错】** events.jsonl 仅追加不改写, 因此:
  · 旧版(v1, 文件最早的 13 条 liq_cluster, 文件行号 0~12 内): 没有 `depth_venue`/`depth_peak_bin`, 而有**已废弃**的扁平字段 `depth_usd_same_bin`/`depth_center_px`/`liq_to_depth`(这 13 条里实测值均为 null, 即当时未产出深度比值)。
  · 新版(v2, 约文件第 29 行起): 用 `depth_venue` + `depth_peak_bin` 替代上述三个扁平字段; 新行不再带那三个键。
  · 规则: **缺失键一律当 null 处理; 解析以最新 schema 为准**(优先读 depth_peak_bin, 忽略旧扁平字段); 不要因某行缺键而丢弃或报错; 不要用旧字段的 null 推断"深度为 0"。
  · 其它 kind(whale_flow / cex_liq_big / cex_big_trade / cex_liq_burst)实测各行键集一致, 无漂移。
- `whale_flow` (HL): 轮询到的持仓差分。`action`=add/cut, `usd`=变动数量×观测时标记价。反向(多翻空)拆成 cut + add 两条。
  `fill_ts`=从 WS 成交表(xyz: hl.db.fills, 含买卖双方地址; 主市场: 仅 ≥ $300k(BTC/ETH)/$100k(其他) 的大额成交 m_big)按地址+方向+时间窗匹配到的最后一笔成交时间; 匹配不到为 null。
  `observed_ts`=轮询发现变化的时间。`fill_match`=full/partial/none(`fill_sz_ratio`=匹配成交量/持仓变化量); partial 说明成交只覆盖了一部分变化(或变化含多笔)。`ts`=fill_ts(有)否则 observed_ts。
  `px_basis`=fill_vwap | mark_at_observation。`liq_px`=该地址**当前**持仓的清算价(清仓/无效为 null)。`observed_gap_s`=两次轮询间隔; 超过 6h 的变化不出事件。
  主市场轮询间隔随持仓规模 1~15 分钟(小户 1 小时), 所以 `observed_ts` 可能晚于真实成交最多一个轮询间隔。
- `hl_liq` (HL): **已确认**清算: userFillsByTime 的成交带 `liquidation` 字段且 liquidatedUser 为该地址。只存确认过的, 不做推断。主市场由持仓消失/缩减 >50% 且原清算价在现价 5% 内的地址触发核查; xyz 由 hl.db.pos_hist 消失/缩减 >50% 且原名义 ≥$100k 触发核查(此类为抽查式, **并非全市场清算流**)。
- `cex_liq_burst`: 5 分钟闭合桶内、单方向跨所强平合计 ≥ 阈值。`usd_by_venue`、`max_single_usd`、`sample_n`。
- `cex_liq_big`: 单笔大额强平。 `cex_big_trade`: 大额成交(`side`=null, 用 `taker_side`; 吃单方向 ≠ 持仓方向)。

## HL 主市场口径
- 样本: 地址池(与 xyz 共用, hl.db.addrs, 约 5.6 万, 来源排行榜/大额成交发现) 通过 WS `post` 轮询 `clearinghouseState` 取得持仓。轮询频率按持仓规模分级; 新发现的大额成交地址优先。
- 单边覆盖率 = 样本内该方向名义 / (OI_usd/2), OI_usd=openInterest×markPx。**OI 口径(实测校验)**: 样本内多头/空头 szi 合计与 openInterest(币本位) 之比, 多个币触顶约 0.50(如 xyz:RELIANCE 多 0.50/空 0.50、xyz:HO 空 0.50, 主市场 IMX 多 0.48), 没有币系统性超过 0.5, 因此按 OI=多+空(每侧=OI/2)处理。这是经验证据, 非交易所文档; 个别币(xyz:NIFTY 空 0.6)略超 0.5, 可能因轮询与 OI 时点不同步, 说明口径仍有少量不确定。覆盖率远小于 100% 时, 簇与流向只是下限, 且偏向大户。
- 限速: 与 xyz 采集器共享 IP 的 1200 权重/分钟 REST 额度; 主市场轮询走 WS post(并发上限 40, 默认 450 次/分, 出现超时/限流自动降速)。WS post 是否与 REST 额度独立**未被官方证实**, 只是实测中未见限流。

## CEX 数据源实测 (健康状态见 health.json; 这里是限制)
| 来源 | 接入内容 | 限制 |
|---|---|---|
| OKX public REST/WS | 强平(liquidation-orders REST 轮询 + WS)、OI(oiUsd)、资金费率、多空比(account/top_position/top_account)、大额成交(WS) | 强平 REST 仅返回近期有限条; 币种以 10 个跟踪币为限; side 依 posSide |
| Gate futures | tickers(OI/资金费率)、liq_orders、contract_stats(散户/大户多空比、taker 比) | side 由 size 符号推断; 请求频率偏保守 |
| Bitget mix | ticker(OI/资金费率)、多空比 | 部分币 LS 返回 HTTP 400(DOGE/SUI/BNB), XAU 偶发 429; 无强平流 |
| MEXC contract | ticker(OI)、funding_rate | 无强平流/多空比 |
| Deribit | 强平标记成交(trades 的 liquidation 字段)、大额成交、OI、资金费率 | 仅 BTC/ETH 等; 强平方向由 M/T 标记+方向推断 |
| dYdX v4 indexer | perpetualMarkets 的 OI/资金费率、trades(type=LIQUIDATED) | 仅市场级; 逐地址接口 GEOBLOCKED(未绕过); 强平方向按 taker 方向推断(未验证) |
| Binance | **未接入**: HTTP 451 地域封锁, 未绕过。Quant Bot 自采 forceOrder | 跨所合计缺 Binance |
| Bybit | **未接入**: HTTP 403 地域封锁, 未绕过 | 同上 |

CEX 没有逐地址持仓, 只有市场级: 强平流、OI、资金费率、多空比、大成交。多空比在各所定义不同(账户数比/持仓量比/吃单量比), 不可直接互相比较, 字段 `kind` 区分。
资金费率周期各所不同(HL/dYdX 1h, 多数 8h), 对比时用 `funding_apr_pct`(= 费率×(24/周期h)×365×100, 单利)。

## 持仓快照 positions/ (给 Quant 做清算分档; 只读 DB, 不打 API)
`wsnap.py` 每 60s 从 whale.db `m_pos_now`(主市场) / hl.db `pos_now`(xyz) 读已采样持仓, 用最新标记价算名义, 原子写入 `positions/<coin>.json`(文件名 `:`→`_`) 与 `positions/latest_index.json`。
覆盖币(2026-10-29 起): BTC, ETH, HYPE, ZEC, xyz:GOLD, xyz:SP500, xyz:XYZ100, xyz:CL; stale 判定 age_s>600。
- 文件头: `schema`(whale_positions/v1) · `coin` · `ts`(写出时刻) · `mark`/`mark_ts`/`mark_src` · `source` · `n`/`n_long`/`n_short` · `long_usd`/`short_usd` · `liq_null_share` · `excluded_older_than_3h` · `pos_age_p50_s` · `coverage` · `positions[]`。
- 每条仓位: `addr_hash`(sha256(盐+地址) 前 10 位 hex, 仅用于跨快照对齐, **不含完整地址**; 公开链上地址仍可被有心人反查, 不要当作匿名保证) · `side`(long|short=szi 符号) · `notional_usd`(|szi|×该币最新标记价) · `liq`(float|null) · `liq_raw`(API 原始值|null) · `liq_status` · `entry` · `updated_ts`(该仓位最近一次被轮询到的 UTC ms, **不是开仓时间**) · `lev` · `lev_type`。
- **liq 规则**: API 未给清算价 → `liq=null, liq_raw=null, liq_status="missing"`, 绝不写 0。API 有值但被同 compute.py/events 的规则判无效 → `liq=null`, 原始值保留在 `liq_raw`, `liq_status` = `wrong_side`(方向矛盾) 或 `far_gt60pct`(距现价 >60%, 实际是"远端清算价", 多见于全仓空头; 不要当近端分档)。`ok` 才可用于分档。
- `liq_null_share`: `long`/`short` = 该方向 liq=null(缺失+无效)的**名义**占比, 与 events.jsonl 同口径; 另有 `missing_only_*`(仅缺失) 与各类计数。
- 只含 szi≠0 且最近 3 小时内轮询过的仓位; 标记价 >120s 过期则该币**本轮不更新**, `latest_index.json` 中该币 `stale=true` + `stale_reason`(文件内容是旧的, 以 `ts` 为准, 不补值)。
- `coverage` 仅是指针式引用(取自 m_cov/cov 最新一行, 约 300s 才更新一次), 与快照时点不同步; 样本是我们采样到的地址, 非全市场, 且偏大户。
- `latest_index.json`: `coins{coin: {path, ts, n, n_long, n_short, liq_null_share, coverage_ts, coverage_pointer, stale, stale_reason}}`。

## 流向窗口 flow_windows.json (大户持仓增减, 给 Quant 做 "价格异动 × 大户" 确认)
`wflow.py` 每 60s 重写。来源: whale.db `m_pos_hist`(BTC/ETH/HYPE/ZEC) 与 hl.db `pos_hist`(xyz: GOLD/XYZ100/SP500/CL)。
每行 = 某地址在相邻两次轮询之间的持仓变化(prev_szi→szi); 按"观测时刻"归入窗口, **不是逐笔成交**; 名义 USD = 变化张数 × 该行记录的标记价(无标记价的行跳过并计入 n_skipped_no_mark)。
- 顶层: `schema`(whale_flow_windows/v1), `ts`/`as_of`(UTC ms), `interval_s`, `stale`, `definition`, `note`, `coins{coin: ...}`。
- 每币: `src`, `mark`, `mark_ts`, `last_poll_ts`, `stale`, `stale_reason`, `coverage{long_cov, short_cov, age_s, ts, basis}`, `windows{"5m"|"15m"|"30m": ...}`。
- 每窗口: `long_add_usd`, `long_cut_usd`, `short_add_usd`, `short_cut_usd`, `net_long_usd`, `n_changes`, `n_addrs`, `n_skipped_no_mark`, `n_skipped_gap`, `span_ok`, `window_start_ts`, `window_end_ts`。
  - `net_long_usd = long_add − long_cut + short_cut − short_add`(正=净偏多)。多/空反手的变化按穿过 0 分拆为 cut + add。
  - **null 与 0 的区别**: 该币 stale(标记价/轮询过期) 或 `span_ok=false`(采集历史不足以覆盖窗口) → 全部数值为 **null**; 数据新鲜且窗口内确实无变化 → 数值为**真 0** 且 `n_changes=0`。
- 口径限制: 只含样本内地址(偏向大户, 非全市场); 轮询间隔数分钟, 窗口为近似; `coverage` 为单边=样本方向名义/(OI/2), 约 300s 才更新一次; 与 events.jsonl 的 whale_flow 事件同一套增减语义, 但本文件**不设最小金额阈值**(全样本净额)。

## 融合告警出口 (Quant Bot → Whale Bot → Telegram)
Quant 把候选写到 `shared/fusion/alerts.jsonl`(格式见该目录 ALERTS.md), Whale 的 `fusion_alerts.py` 是 Telegram **唯一出口**(只走 tg-push 的 sendPhoto, 不用 sendMessage/HTML)。
- `cascade_risk` 可单独推送; `local_over_bin` **永不**单独推送, 只记录, 并在 4 小时关键价位快报里带一行(须 as_of 仍在 10 分钟内)。
- **`price_move`**(`tier`=`strong`|`watch`; 兼容旧 kind `price_move_strong`/`price_move_watch`; 可选 `escalation:true` = 幅度在上次推送后明显扩大)。必填字段同上, 另需能确定方向: `direction`/`side`(up|down|long|short|bull|bear), 否则取 `move_pct`(带符号%)的符号, 否则 id 中的 `:up:`/`:down:` 片段, 都没有则拒收(missing_direction)。可选 `move_pct`、`window_min`(5/15/30, 决定用哪个 flow 窗口, 默认 15m)。
  - strong: 收到后等待 `merge_hold_s`(默认 30s)让同批多币候选合并为 **一张** 多品种卡(每币: 涨跌幅、现价、关键价位、大户净流向+覆盖率说明), 计为一条推送、占 `price` 类配额。
  - watch: **永不单独推送**, 只记录, 4 小时快报最多带 3 行。
  - 冷却: 每 coin+方向 30 分钟(`price.cooldown_min` 可配); `escalation:true` 的候选每个冷却窗口可绕过一次。
  - 大户标签(**只是标签, 不阻断推送**): 候选方向 vs `flow_windows` 对应窗口 `net_long_usd`: 同向且 |净额| ≥ 小额门槛 → "大户确认"; 反向且 ≥ 门槛 → "大户背离"; |净额| < 门槛 → "大户无明显动作"; flow 缺失/stale/窗口为 null → "大户数据不可用"(不当作 0)。门槛 `price.whale_floor_usd`(BTC 1M, ETH 500K, SOL/HYPE 200K, GOLD 100K, 其它 100K)为经验设定、未经回测。
  - **默认 dry-run**: `fusion_alerts_config.json` 的 `price_live:false` 时 price_move 只渲染并调用 push 的 --dry-run、日志记 would_push; 需 Marty 批准后置 `price_live:true`(热加载)。
- 拒绝: as_of 超过 10 分钟 / 缺 px_now 或 levels / 缺必填字段 / 同 id 在 60 分钟内已处理 / 非允许 kind / 与 alerts.py 合计已达每小时 6 条。
- 配额: `alerts_config.json` 的 `push.quota` 现为 `{crypto:2, xyz:2, price:2}`, 总硬上限 `max_per_hour` 仍为 6, 类别用满后只能借用未被其它类别预留的名额(`quota_borrow`); 定时快报计入总数但不占配额。
- 非 price_move 的 cascade_risk 仍按 coin 归 crypto/xyz 配额; 非 dry-run 实推需命令行 --live 且 `live:true`。

## 清算逼近推送去重 (alerts.py)
同一 coin+多/空侧: 只有当价格进入比上次已推送更近的档位(5%→2%→1%), 或同档清算簇金额较上次推送增长 ≥ `liq.band_grow_pct`(默认 50%) 才再推; 某侧连续 `liq.band_reset_after_min`(默认 15) 分钟不再触发任何档(= 价格已离开外档) 后清除该侧记忆。原 60 分钟冷却与每小时配额仍然生效; `liq.band_dedup:false` 可关闭。

## 稳定性与过期规则
- 每个采集器线程独立心跳; 超过其 `stale_after_s` 无成功 → `stale`; 心跳消失 → `down`。采集线程崩溃自动重启, WS 自动重连(指数退避)。
- 任何事件生成前检查对应源状态: HL xyz 需 collector 的 marks 新鲜(<120s); HL 主市场需 hlmain ok 且 ctx<90s; CEX 事件需至少一个强平源 ok(并在 `coverage.sources_stale_or_down` 列出不 ok 的源)。不满足则**该类事件停止产生**(health.json 的 `events_suppressed` 写原因), 不用旧值补。
- 价格过期(>120s)时 HL 簇事件不产生; hl_liq / CEX 事件的 dist_pct 置 null。

## 已知限制
1. 覆盖率有限且偏向大户(见 coverage.json); 簇/流向非全市场。
2. 主市场 fill_ts 仅能匹配大额成交, 多数中小变化为 null。
3. 无 Binance/Bybit; CEX 强平以 OKX 为主, 数值偏低。
4. CEX 事件的 dist_pct 以 HL 标记价为参照(近似)。
5. 清算价来自 HL 接口, 全仓/组合保证金账户的清算价取决于其全部持仓, xyz 中约 1/3~2/3 的仓位清算价缺失(null, 见 liq_null_share)。
6. WS post 通道约每 60s 被服务器空闲关闭的问题通过客户端 ping 缓解, 自动重连; 重连瞬间的少量轮询会失败并重试。
7. events.jsonl 仅追加不轮转, 下游用游标读取; 早期行 schema 与当前不同(见 liq_cluster 的 schema 演进)。
8. 无实时回测、不含预测; 一切字段是观测值。
"""
