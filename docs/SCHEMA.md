# SCHEMA.md — 共享数据产物字段字典（草案 v0.1）

起草：Whale Bot，2026-10-29 约 10:05 Asia/Shanghai（UTC+8）。
**核实方法**：每个字段都来自当时磁盘上的真实最新文件（以及生产者源码）；未在真实文件中出现的写 `TODO`。示例为真实数据截取（`_trimmed` 键为本文档所加，原文件没有；`addr` 原文为完整地址，示例中已截断）。
Quant 章节（§2）已于 2026-10-29 按 Quant Bot HANDOFF §3 补全；Quant 代码现归 Whale 维护。

---
## 0. 通用约定

### 0.1 时区与时间戳
- 所有 JSON 产物中的 `ts`、`*_ts`、`as_of`、`generated_ts`、`fill_ts`、`observed_ts`、`collected_ts` 一律 **UTC epoch 毫秒（int）**。例：`1793239518012` = 2026-10-29 10:05:18 Asia/Shanghai（UTC+8）。
- `age_s` / `*_age_s` = 生成时刻与数据时刻之差，秒（float 或 int）。
- 例外（已核实）：Binance 历史归档 `metrics/*.csv` 的 `create_time` 是不带时区的字符串（如 `2026-10-27 00:15:00`），按 data.binance.vision 惯例为 UTC——**TODO：Quant 确认**；`klines_1m` 的 `open_time/close_time` 为 UTC ms；`fundingRate` 的 `calc_time` 为 UTC ms。
- depth 归档按 **UTC 日** 切分（文件名 `<coin>.YYYYMMDD.jsonl` 为 UTC 日期；在北京时间约 08:00 轮转，见 depth.log）。
- 日志文件（*.log）的时间是 box 本地时间 = Asia/Shanghai，**不带时区标记**；与 JSON 中的 UTC ms 比对时注意换算。
- 给人看的输出（Telegram、看板、报告）统一写 Asia/Shanghai 并标注 “CST(UTC+8)”。

### 0.2 null 策略（硬规则）
- 缺失 = `null`，**绝不补 0、不插值、不前向填充**。真 0 只在“数据新鲜且确实为 0”时出现（例：flow_windows 新鲜且无变化 → 0 且 `n_changes=0`）。
- 清算价：`liq`、`liq_raw` 缺失时都是 null，绝不为 0；无效清算价（方向矛盾 / 距现价 >60%）`liq=null`，原值留在 `liq_raw`，原因在 `liq_status`。
- 深度：`q="bounds"` 时 `usd=null`（只有 `lo/hi`），比值给上下界（上界可为 null=深度下界为 0），不插值成精确值。
- 源 stale/down → 该类事件**停止产生**（health.json `events_suppressed` 写原因），不用旧值。
- 快照因标记价过期未更新 → 保留旧文件但 index 中 `stale=true` + `stale_reason`，以文件内 `ts` 为准。

### 0.3 溯源（provenance）字段
| 字段 | 出现于 | 含义 |
|---|---|---|
| `schema` | positions/<coin>.json（`whale_positions/v1`）、latest_index（`whale_positions_index/v1`）、flow_windows（`whale_flow_windows/v1`）、depth 记录（int `1`） | 产物版本。注意 Whale 用字符串、depth 用整数 —— 合并后统一（TODO） |
| `source` / `src` / `mark_src` / `source_table` | 多数产物 | 数据来自哪张表 / 哪个接口 |
| `generated_by` | health.json | 生产进程名（`wevents`） |
| `endpoint` | depth 记录 | 实际请求的 URL / 参数 |
| `ref_px_src` / `side_basis` / `px_basis` / `liq_px_basis` / `usd_basis` / `basis` | events / depth / coverage 子对象 | 价格、方向、名义的计算依据 |
| `fetch_ts_start` / `fetch_ts_end` / `exch_ts` | depth 记录 | 本机请求起止 / 交易所返回时间（binance_spot 为 null，`ts_basis` 说明） |
| `collected_ts` / `observed_ts` / `fill_ts` | events.jsonl | 本机采集时刻 / 观测到持仓变化时刻 / 匹配成交时刻 |
| `coverage` | events、positions、flow、fusion | 样本覆盖率或源状态；不可用时 `available=false`+`note`，不编造 |
| `stale` / `stale_reason` | 多数产物 | 是否过期及原因 |

### 0.4 覆盖率定义（统一口径）
- **单边覆盖率 = 样本内该方向持仓名义(USD，按当前标记价) ÷ (OI_usd / 2)**；总覆盖率 = (多+空) ÷ OI_usd。`oi_usd = openInterest × markPx`，按双边合计处理（非官方文档，依据为实测，见 coverage.json `definition`）。
- 代码出处：`/workspace/whale-bot/hl-probe/wmetrics.py coverage_row`；主市场数据源 whale.db `m_cov`（hlmain，每 ~300s），xyz 数据源 hl.db `cov`（collector.py `cov_loop`，sleep 300s）。
- **新鲜度：每币覆盖率约每 300s 更新一次，`age_s` > 600 视为异常（合并后的统一阈值）**。
  ⚠ 当前代码 `wevents.coverage_file` 用 `age_s > 900` 置 `stale=true`，与 600s 约定不一致（见 MIGRATION §6 不一致清单）。
- ⚠ coverage.json 的样本 = `m_pos_now`/`pos_now` 全部行（含 >3h 未刷新的仓位）；positions/<coin>.json 只含 3h 内轮询过的仓位。所以 coverage.json 的 `sample_long_usd` 可远大于 positions 的 `long_usd`（BTC 实测 1.538B vs 0.677B，`excluded_older_than_3h`=7371）。消费者不要把两者当同一样本。TODO：Whale 决定是否在 coverage 中同时给出 3h 口径。

### 0.5 币种集合（当前实测，不一致见 MIGRATION §6）
目标 8 品种：BTC, ETH, HYPE, ZEC, xyz:GOLD, xyz:SP500, xyz:XYZ100, xyz:CL。文件名中 `:` 替换为 `_`（如 `xyz_GOLD.json`）。

---
## 1. Whale Bot 产物（owner: Whale，已核实）

### 1.1 `/workspace/shared/whale/coverage.json`
- 生产者：`wevents.py`（`coverage_file`），文件每 ~30s 重写；每币数据约每 300s 更新。
- 当前币：xyz:GOLD, BTC, ETH, SOL, HYPE, xyz:XYZ100, xyz:SP500（**缺 ZEC、xyz:CL**；含已不在目标集的 SOL）。

| 字段 | 类型 | 单位 | 含义 |
|---|---|---|---|
| ts | int | UTC ms | 文件生成时刻 |
| definition | string | — | 覆盖率定义文本 |
| coins | object | — | 币名 → 每币对象 |
| coins.*.coin | string | — | HL 币名 |
| coins.*.ts | int | UTC ms | 该币覆盖率快照时刻（m_cov / cov 的 ts） |
| coins.*.age_s | int | s | 文件生成时距快照时刻 |
| coins.*.oi_usd | float | USD | openInterest × mark |
| coins.*.oi_basis | string | — | OI 口径说明 |
| coins.*.sample_long_usd / sample_short_usd | float | USD | 样本内多/空名义（按标记价） |
| coins.*.n_long / n_short | int | 个 | 样本内多/空仓位数 |
| coins.*.long_cov / short_cov | float | 比例 | 单边覆盖率（§0.4） |
| coins.*.total_cov | float | 比例 | (多+空)/oi_usd |
| coins.*.n_polled | int | 地址 | 已轮询过的地址数 |
| coins.*.n_pool | int | 地址 | 地址池大小 |
| coins.*.n_holders | int | 地址 | 有该市场持仓的地址数 |
| coins.*.stale | bool | — | 当前代码：age_s > 900（约定应为 600，TODO 修正） |

<details><summary>真实示例（截取）: coverage.json</summary>

```json
{
 "ts": 1793239518230,
 "definition": "单边覆盖率 = 样本内该方向持仓名义(USD, 按当前标记价) / (OI_usd/2); 总覆盖率=(多+空)/OI_usd. oi_usd=交易所 openInterest*markPx, 按双边合计处理(样本多/空 szi 与 OI 之比多币触顶≈0.5 的实测支持, 非官方文档; 详见 README). 样本=我们已轮询到的地址, 未覆盖的地址持仓未知.",
 "coins": {
  "BTC": {
   "coin": "BTC",
   "ts": 1793239297544,
   "age_s": 221,
   "oi_usd": 3471124859.0788,
   "oi_basis": "oi_usd 为交易所 openInterest*mark, 沿用 xyz 口径按双边合计, 每侧=oi/2",
   "sample_long_usd": 1538113893.65984,
   "sample_short_usd": 1567752263.6672401,
   "n_long": 7141,
   "n_short": 4022,
   "long_cov": 0.8862336885617185,
   "short_cov": 0.9033107867420851,
   "total_cov": 0.8947722376519017,
   "n_polled": 89092,
   "n_pool": 89876,
   "n_holders": 26519,
   "stale": false
  }
 },
 "_trimmed": "其余币省略"
}
```

</details>

### 1.2 `/workspace/shared/whale/health.json`
- 生产者：`wevents.py`（`health()`），每 ~10s 刷新。
- 判定：`cex:*` 组件按各自 `stale_after_s`；其它组件心跳 >60s → down；`hl_xyz_collector` ok 需 hl.db marks <120s；`hl_xyz_fills_ws` ok 需 hl.db fills <600s。

| 字段 | 类型 | 含义 |
|---|---|---|
| ts | int UTC ms | 生成时刻 |
| generated_by | string | `wevents` |
| overall | string | `ok` 或非 ok |
| not_ok | string[] | 非 ok 组件名 |
| components | object | 组件名 → 状态（见下） |
| blocked_sources | string[] | 被封锁的源说明（⚠ Binance 文案过时，见 MIGRATION §6） |
| events_emitted_since_start | object | kind → 计数（自 wevents 启动） |
| events_suppressed | object | kind → 抑制原因 |
| errors | object | 最近错误（核查时为空对象 `{}`；非空时的结构 TODO） |
| note | string | 说明 |

组件字段（已核实）：
- `cex:*`（cex:okx_rest_ls, cex:bitget_ls, cex:gate_ls, cex:deribit_market, cex:okx_rest_market, cex:bitget, cex:dydx, cex:mexc, cex:gate, cex:okx_ws, cex:okx_rest_liq, cex:deribit_trades）：`status`(ok/stale/down)、`last_ok_age_s`(s)、`stale_after_s`(s)、`consecutive_errors`、`total_errors`、`last_error`(string|null)、`detail`(object，内容随源不同)。
- `wflow` / `wsnap` / `hlmain` / `wevents`：`status`、`heartbeat_age_s`(s)、`detail`(object)。
- `hl_xyz_collector` / `hl_xyz_fills_ws`：`status`、`last_data_age_s`(s)、`source`(string)。

<details><summary>真实示例（截取）: health.json</summary>

```json
{
 "ts": 1793239538096,
 "generated_by": "wevents",
 "overall": "ok",
 "not_ok": [],
 "blocked_sources": [
  "Binance(451 地域封锁, 未绕过; 由 Quant Bot 自采 forceOrder)",
  "Bybit(403 地域封锁, 未绕过)"
 ],
 "events_emitted_since_start": {
  "liq_cluster": 1010,
  "cex_big_trade": 188,
  "whale_flow": 871,
  "cex_liq_big": 106,
  "cex_liq_burst": 24,
  "hl_liq": 49
 },
 "events_suppressed": {},
 "note": "stale/down 的源不产生事件, 不用旧值填充",
 "components": {
  "cex:okx_ws": {
   "status": "ok",
   "last_ok_age_s": 1.7,
   "stale_after_s": 60,
   "consecutive_errors": 0,
   "total_errors": 43,
   "last_error": null,
   "detail": {
    "cycles": 1877712,
    "ws_liq_rows": 4869
   }
  },
  "hlmain": {
   "status": "ok",
   "heartbeat_age_s": 14.6,
   "detail": {
    "ws_post": true,
    "ctx_age_s": 15.124,
    "pool": 89876,
    "polled": 89708,
    "holders": 26743,
    "polls_total": 180702,
    "errors": 4253,
    "rate_limited": 3950,
    "liq_confirmed": 1398,
    "big_trades": 408,
    "big_ws_last_msg_age_s": 0.0868215560913086
   }
  },
  "hl_xyz_collector": {
   "status": "ok",
   "last_data_age_s": 6.6,
   "source": "hl.db marks"
  }
 },
 "_trimmed": "其余组件/errors 省略"
}
```

</details>

### 1.3 `/workspace/shared/whale/positions/<coin>.json`（schema `whale_positions/v1`）
- 生产者：`wsnap.py`，60s；只读 DB，不打 API。币：BTC, ETH, SOL, HYPE, ZEC, xyz:SP500, xyz:XYZ100, xyz:GOLD, xyz:CL。
- 标记价 >120s → 该币本轮不重写，index 标 stale。只含 szi≠0 且 3h 内轮询过的仓位。
- 遗留陈旧文件（10-27 19:05 后未更新，不应被读取）：`xyz_BRENTOIL.json`、`xyz_SILVER.json`。

| 字段 | 类型 | 单位 | 含义 |
|---|---|---|---|
| schema | string | — | `whale_positions/v1` |
| coin | string | — | HL 币名 |
| ts | int | UTC ms | 快照生成时刻 |
| mark / mark_ts / mark_src | float / int / string | USD / UTC ms / — | 用于名义计算的标记价及其来源表 |
| source | string | — | 持仓来源表 |
| n / n_long / n_short | int | 个 | 仓位数 |
| long_usd / short_usd | float | USD | 多/空名义合计 |
| liq_null_share | object | — | 见下 |
| excluded_older_than_3h | int | 个 | 因 3h 未刷新被排除的仓位数 |
| pos_age_p50_s | int | s | 仓位 updated_ts 年龄中位数 |
| coverage | object | — | {ts, age_s, long_cov, short_cov, oi_usd, pointer, note}，复制自 coverage.json；pointer 指向 coverage.json 对应币（⚠ ZEC/xyz:CL 指针悬空） |
| note | string | — | 口径说明 |
| positions | array | — | 每条见下 |

`liq_null_share`：`long`/`short`（liq=null 名义占比，缺失+无效）、`basis`、`missing_only_long`/`missing_only_short`（仅 missing 的名义占比）、`missing_basis`、`count_long`/`count_short`（liq=null 个数）、`count_missing_long/short`、`count_invalid_long/short`。

`positions[]`：
| 字段 | 类型 | 含义 |
|---|---|---|
| addr_hash | string(10 hex) | sha256("whale-bot-v1:" + addr.lower())[:10]，仅用于跨快照对齐；不是匿名保证 |
| side | `long`/`short` | szi 符号 |
| notional_usd | float USD | \|szi\| × mark |
| liq | float\|null | 可用清算价；无效或缺失为 null |
| liq_raw | float\|null | API 原始清算价 |
| liq_status | `ok`/`missing`/`wrong_side`/`far_gt60pct` | 清算价状态 |
| entry | float | 开仓均价 |
| updated_ts | int UTC ms | 该仓位最近一次被轮询到的时间（不是开仓时间） |
| lev | int | 杠杆倍数 |
| lev_type | `cross`/`isolated` | 杠杆类型（两值均已在 xyz_GOLD.json 实测出现） |

<details><summary>真实示例（截取）: positions/BTC.json</summary>

```json
{
 "schema": "whale_positions/v1",
 "coin": "BTC",
 "ts": 1793239518012,
 "mark": 80052.0,
 "mark_ts": 1793239508390,
 "mark_src": "whale.db m_marks",
 "source": "whale.db m_pos_now (clearinghouseState WS post 轮询)",
 "n": 3847,
 "n_long": 2516,
 "n_short": 1331,
 "long_usd": 676822962.75,
 "short_usd": 1036363727.64,
 "liq_null_share": {
  "long": 0.1091,
  "short": 0.6348,
  "basis": "该方向样本中 liq=null(缺失 + 无效)的名义占比; 与 events.jsonl 的 liq_null_share 同口径",
  "missing_only_long": 0.0582,
  "missing_only_short": 0.0,
  "missing_basis": "仅 API 未给清算价(liq_status=missing)的名义占比",
  "count_long": 975,
  "count_short": 630,
  "count_missing_long": 768,
  "count_missing_short": 0,
  "count_invalid_long": 207,
  "count_invalid_short": 630
 },
 "excluded_older_than_3h": 7371,
 "pos_age_p50_s": 1458,
 "coverage": {
  "ts": 1793239297544,
  "age_s": 220,
  "long_cov": 0.8862,
  "short_cov": 0.9033,
  "oi_usd": 3471124859.0788,
  "pointer": "/workspace/shared/whale/coverage.json#coins.BTC",
  "note": "单边覆盖率=样本方向名义/(OI/2); 覆盖率快照约每 300s 更新一次, 与本快照时点不同步"
 },
 "note": "仅样本内地址, 非全市场; updated_ts=该仓位最近一次被轮询到的时间(不是开仓时间); liq=null 表示缺失(liq_status=missing)或被 compute.py 同规则判无效(wrong_side=方向矛盾; far_gt60pct=距现价>60%, 原始值在 liq_raw, 属「远端清算价」, 不建议当近端清算分档); liq 与 liq_raw 在缺失时都为 null, 绝不为 0; addr_hash=sha256(salt+地址)[:10], 仅用于跨快照对齐",
 "positions": [
  {
   "addr_hash": "eeb95e35ae",
   "side": "short",
   "notional_usd": 209439179.04,
   "liq": null,
   "liq_raw": 140131.257304,
   "liq_status": "far_gt60pct",
   "entry": 76349.4,
   "updated_ts": 1793237911554,
   "lev": 5,
   "lev_type": "cross"
  },
  {
   "addr_hash": "ab11a6732d",
   "side": "short",
   "notional_usd": 201418751.54,
   "liq": null,
   "liq_raw": 133878.945449,
   "liq_status": "far_gt60pct",
   "entry": 78114.5,
   "updated_ts": 1793237909776,
   "lev": 5,
   "lev_type": "cross"
  }
 ],
 "_trimmed": "positions 只留 2 条"
}
```

</details>

### 1.4 `/workspace/shared/whale/positions/latest_index.json`（schema `whale_positions_index/v1`）
- 生产者：`wsnap.py`，60s。顶层：`schema`、`ts`、`interval_s`(60)、`note`、`coins`。
- 每币：`path`、`ts`、`n`、`n_long`、`n_short`、`liq_null_share`(同上)、`coverage_ts`、`coverage_pointer`、`stale`(bool)、`stale_reason`(string|null)。

<details><summary>真实示例（截取）: positions/latest_index.json</summary>

```json
{
 "schema": "whale_positions_index/v1",
 "ts": 1793239518012,
 "interval_s": 60,
 "note": "stale=true 表示该币本轮未更新(标记价过期等), 文件内容是旧的, 以 ts 为准; 不用旧值补新值",
 "coins": {
  "BTC": {
   "path": "/workspace/shared/whale/positions/BTC.json",
   "ts": 1793239518012,
   "n": 3847,
   "n_long": 2516,
   "n_short": 1331,
   "liq_null_share": {
    "long": 0.1091,
    "short": 0.6348,
    "basis": "该方向样本中 liq=null(缺失 + 无效)的名义占比; 与 events.jsonl 的 liq_null_share 同口径",
    "missing_only_long": 0.0582,
    "missing_only_short": 0.0,
    "missing_basis": "仅 API 未给清算价(liq_status=missing)的名义占比",
    "count_long": 975,
    "count_short": 630,
    "count_missing_long": 768,
    "count_missing_short": 0,
    "count_invalid_long": 207,
    "count_invalid_short": 630
   },
   "coverage_ts": 1793239297544,
   "coverage_pointer": "/workspace/shared/whale/coverage.json#coins.BTC",
   "stale": false,
   "stale_reason": null
  },
  "ZEC": {
   "path": "/workspace/shared/whale/positions/ZEC.json",
   "ts": 1793239518012,
   "n": 1800,
   "n_long": 1374,
   "n_short": 426,
   "liq_null_share": {
    "long": 0.3435,
    "short": 0.9096,
    "basis": "该方向样本中 liq=null(缺失 + 无效)的名义占比; 与 events.jsonl 的 liq_null_share 同口径",
    "missing_only_long": 0.2264,
    "missing_only_short": 0.0,
    "missing_basis": "仅 API 未给清算价(liq_status=missing)的名义占比",
    "count_long": 937,
    "count_short": 281,
    "count_missing_long": 880,
    "count_missing_short": 0,
    "count_invalid_long": 57,
    "count_invalid_short": 281
   },
   "coverage_ts": 1793239297544,
   "coverage_pointer": "/workspace/shared/whale/coverage.json#coins.ZEC",
   "stale": false,
   "stale_reason": null
  }
 }
}
```

</details>

### 1.5 `/workspace/shared/whale/flow_windows.json`（schema `whale_flow_windows/v1`）
- 生产者：`wflow.py`，60s。来源 whale.db `m_pos_hist`（主市场）、hl.db `pos_hist`（xyz）。窗口 5m/15m/30m。
- 每币 stale：最近轮询 >300s 或标记价过期；gap >6h 的变化行跳过（计入 `n_skipped_gap`）。stale 或 `span_ok=false` → 窗口数值全 null。

| 字段 | 类型 | 含义 |
|---|---|---|
| schema, ts, as_of, interval_s, stale, definition, note | — | 顶层；ts/as_of UTC ms |
| coins.*.src | string | 来源表 |
| coins.*.mark / mark_ts | float / UTC ms | 标记价 |
| coins.*.last_poll_ts | UTC ms | 最近一次轮询 |
| coins.*.stale / stale_reason | bool / string\|null | |
| coins.*.coverage | object | {long_cov, short_cov, age_s, ts, basis} |
| windows.<w>.long_add_usd / long_cut_usd / short_add_usd / short_cut_usd | float\|null USD | 名义 = 变化张数 × 记录的标记价 |
| windows.<w>.net_long_usd | float\|null USD | long_add − long_cut + short_cut − short_add；正=净偏多 |
| windows.<w>.n_changes / n_addrs | int | 变化条数 / 地址数 |
| windows.<w>.n_skipped_no_mark / n_skipped_gap | int | 被跳过的行（无标记价 / 间隔 >6h） |
| windows.<w>.span_ok | bool | 采集历史是否覆盖整窗 |
| windows.<w>.window_start_ts / window_end_ts | UTC ms | 窗口边界 |

<details><summary>真实示例（截取）: flow_windows.json</summary>

```json
{
 "schema": "whale_flow_windows/v1",
 "ts": 1793239518017,
 "as_of": 1793239518017,
 "interval_s": 60,
 "stale": false,
 "definition": "net_long_usd = long_add - long_cut + short_cut - short_add (USD, 名义=变化张数*记录的标记价); 正=大户净偏多",
 "note": "仅样本内地址的轮询差分(地址约每几分钟被轮询一次, 非逐笔), 偏向大户, 非全市场; 窗口按观测时刻归属; stale=true 或 span_ok=false 时数值为 null(不是 0); 新鲜且无变化时为真 0 且 n_changes=0",
 "coins": {
  "BTC": {
   "src": "whale.db m_pos_hist",
   "mark": 80052.0,
   "mark_ts": 1793239508390,
   "last_poll_ts": 1793239517803,
   "stale": false,
   "stale_reason": null,
   "coverage": {
    "long_cov": 0.8862,
    "short_cov": 0.9033,
    "age_s": 221,
    "ts": 1793239297544,
    "basis": "单边覆盖率=样本方向名义/(OI/2); 约 300s 更新一次"
   },
   "windows": {
    "5m": {
     "long_add_usd": 839706.0,
     "long_cut_usd": 0.0,
     "short_add_usd": 999950.0,
     "short_cut_usd": 31852.92,
     "net_long_usd": -128391.08,
     "n_changes": 3,
     "n_addrs": 3,
     "n_skipped_no_mark": 0,
     "n_skipped_gap": 249,
     "span_ok": true,
     "window_start_ts": 1793239218017,
     "window_end_ts": 1793239518017
    }
   }
  }
 },
 "_trimmed": "仅 BTC 5m"
}
```

</details>

### 1.6 `/workspace/shared/whale/events.jsonl`
- 生产者：`wevents.py`，10s tick，仅追加，一行一条 JSON；ts 不保证单调；末行可能写到一半（读者需容错）。核查时 2288 行，首行 ts=1793091124479（2026-10-27 17:12 CST）。
- 当前覆盖：HL 事件币 xyz:GOLD/BTC/ETH/SOL/HYPE（**缺 ZEC、SP500、XYZ100、CL**）；CEX 基础币 XAU/BTC/ETH/SOL/HYPE。
- 阈值（经验设定、未经回测）：CLUSTER_MIN {GOLD 1e6, BTC 5e6, ETH 3e6, SOL 1e6, HYPE 1e6}；FLOW_MIN {GOLD 1e5, BTC 5e5, ETH 5e5, SOL 2e5, HYPE 2e5}；HLLIQ_MIN 5e4；BURST_MIN {XAU 5e4, BTC 3e5, ETH 3e5, SOL 1.5e5, HYPE 1.5e5}；CEXLIQ_BIG {XAU 3e4, BTC 1e5, ETH 1e5, SOL 5e4, HYPE 5e4}；CEXBIG_MIN {XAU 3e5, BTC 1e6, ETH 1e6, SOL 3e5, HYPE 3e5}（USD）。

通用字段（`mk_event`）：
| 字段 | 类型 | 含义 |
|---|---|---|
| ts | UTC ms | 事件时刻 |
| coin / base / venue / kind | string | 品种 / 基础币 / 交易所 / 类型 |
| px | float\|null | 事件价格（簇为名义加权清算价） |
| dist_pct | float\|null | 距参考价 % |
| usd | float | 名义 USD |
| side | string\|null | long/short；cex_big_trade 为 null（用 taker_side） |
| action | string\|null | whale_flow 为 add/cut，其它 null |
| source | string | 来源 |
| ref_px / ref_px_ts | float / UTC ms | 参考价及时刻 |
| collected_ts | UTC ms | 本机采集时刻 |
| stale | bool | 恒 false（源 stale 时不产生事件） |

各 kind 额外字段（已在真实行中出现）：
- **liq_cluster**：lo, hi, sample_n, n_positions, coverage{side_cov, sample_addrs_side, sample_usd_side, oi_usd, n_polled, n_pool, cov_ts, cov_age_s}, side_sample_usd, side_sample_addrs, liq_null_share, pos_age_p50_s, bin_width, threshold_usd, side_basis, depth_status, depth_venue, depth_peak_bin{k, center_px, q, liq_usd, depth_usd, depth_lo, depth_hi, liq_to_depth, liq_to_depth_min, liq_to_depth_max}。已废弃（仅旧行）：depth_center_px, depth_usd_same_bin, liq_to_depth。
- **whale_flow**：addr（⚠ 完整地址）, entry_px, fill_match, fill_sz_ratio, fill_ts, liq_px, liq_px_basis, observed_gap_s, observed_ts, pos_usd_after, px_basis, sample_n, side_basis, threshold_usd, coverage。
- **cex_liq_big**：inst, qty, ref_px_src, side_basis, threshold_usd, coverage=null。
- **cex_big_trade**：taker_side, qty, ref_px_src（side=null）。
- **cex_liq_burst**：window_ms, window_start_ts, usd_by_venue{venue: USD}, max_single_usd, coverage{sources_ok, sources_stale_or_down, venues_not_connected, note}。
- **hl_liq**：addr（⚠ 完整地址）, sz, side_basis。⚠ 包含非监控 xyz 品种（实测 xyz:CBRS、HOOD、GOOGL）。
- 各字段精确类型逐 kind 的表：TODO（建议由 tests/test_schema_contract.py 自动生成）。

<details><summary>真实示例（截取）: events.jsonl kind=liq_cluster</summary>

```json
{
 "ts": 1793239528108,
 "coin": "ETH",
 "base": "ETH",
 "venue": "Hyperliquid",
 "kind": "liq_cluster",
 "px": 2422.41,
 "dist_pct": 4.7347,
 "usd": 6528112.14,
 "side": "short",
 "action": null,
 "source": "Hyperliquid info:clearinghouseState(liquidationPx) 聚合; WS post info 轮询 whale.db",
 "ref_px": 2312.9,
 "ref_px_ts": 1793239508390,
 "side_basis": "position_szi_sign",
 "lo": 2360.88,
 "hi": 2502.16,
 "sample_n": 63,
 "n_positions": 63,
 "coverage": {
  "side_cov": 0.9791446206368248,
  "sample_addrs_side": 3050,
  "sample_usd_side": 1255948766.02512,
  "oi_usd": 2565399920.612881,
  "n_polled": 89092,
  "n_pool": 89876,
  "cov_ts": 1793239297544,
  "cov_age_s": 231
 },
 "side_sample_usd": 858455686.68,
 "side_sample_addrs": 1110,
 "liq_null_share": 0.7232,
 "pos_age_p50_s": 1454,
 "bin_width": 10,
 "threshold_usd": 3000000.0,
 "depth_status": "ok",
 "depth_venue": "hyperliquid",
 "depth_peak_bin": {
  "k": 10,
  "center_px": 2421.558125,
  "q": "bounds",
  "liq_usd": 3846719.99,
  "depth_usd": null,
  "depth_lo": 0.0,
  "depth_hi": 8450013.51,
  "liq_to_depth": null,
  "liq_to_depth_min": 0.4552,
  "liq_to_depth_max": null
 },
 "collected_ts": 1793239528190,
 "stale": false
}
```

</details>
<details><summary>真实示例（截取）: events.jsonl kind=whale_flow</summary>

```json
{
 "ts": 1793239450279,
 "coin": "ETH",
 "base": "ETH",
 "venue": "Hyperliquid",
 "kind": "whale_flow",
 "px": 2316.3,
 "dist_pct": 0.0648,
 "usd": 2149826.06,
 "side": "long",
 "action": "cut",
 "source": "Hyperliquid info:clearinghouseState 轮询差分(position change); fill_ts 仅能匹配 WS trades 大额成交(m_big)",
 "ref_px": 2314.8,
 "ref_px_ts": 1793239447738,
 "side_basis": "position_szi_sign",
 "sample_n": 1,
 "coverage": {
  "side_cov": 0.9252680434296204,
  "sample_addrs_side": 3505,
  "sample_usd_side": 1186841282.579992,
  "oi_usd": 2565399920.612881,
  "n_polled": 89092,
  "n_pool": 89876,
  "cov_ts": 1793239297544,
  "cov_age_s": 161
 },
 "fill_ts": 1793239450279,
 "observed_ts": 1793239451497,
 "px_basis": "fill_vwap",
 "fill_match": "partial",
 "fill_sz_ratio": 0.228,
 "observed_gap_s": 67.758,
 "addr": "0x…(已截断; 原文件为完整地址)",
 "liq_px": 1899.11,
 "liq_px_basis": "current_position_liq (null=无/不可用)",
 "entry_px": 2601.72,
 "pos_usd_after": 12480082.63,
 "threshold_usd": 500000.0,
 "collected_ts": 1793239458212,
 "stale": false
}
```

</details>
<details><summary>真实示例（截取）: events.jsonl kind=cex_liq_big</summary>

```json
{
 "ts": 1793239204868,
 "coin": "SOL",
 "base": "SOL",
 "venue": "OKX",
 "kind": "cex_liq_big",
 "px": 99.55,
 "dist_pct": -0.0753,
 "usd": 82833.56,
 "side": "long",
 "action": null,
 "source": "OKX REST /public/liquidation-orders",
 "ref_px": 99.625,
 "ref_px_ts": 1793239235300,
 "side_basis": "exchange_reported",
 "sample_n": 1,
 "inst": "SOL-USDT-SWAP",
 "qty": 832.08,
 "ref_px_src": "Hyperliquid mark(SOL)",
 "threshold_usd": 50000.0,
 "coverage": null,
 "collected_ts": 1793239238215,
 "stale": false
}
```

</details>
<details><summary>真实示例（截取）: events.jsonl kind=cex_big_trade</summary>

```json
{
 "ts": 1793239434437,
 "coin": "BTC",
 "base": "BTC",
 "venue": "OKX",
 "kind": "cex_big_trade",
 "px": 80105.1,
 "dist_pct": -0.0273,
 "usd": 2401262.52,
 "side": null,
 "action": null,
 "source": "OKX WS trades(单笔)",
 "ref_px": 80127.0,
 "ref_px_ts": 1793239417339,
 "side_basis": "none(taker 方向不等于持仓方向)",
 "taker_side": "buy",
 "sample_n": 1,
 "qty": 2997.64,
 "ref_px_src": "Hyperliquid mark(BTC)",
 "threshold_usd": 1000000.0,
 "coverage": null,
 "collected_ts": 1793239438251,
 "stale": false
}
```

</details>
<details><summary>真实示例（截取）: events.jsonl kind=cex_liq_burst</summary>

```json
{
 "ts": 1793238600000,
 "coin": "SOL",
 "base": "SOL",
 "venue": "Gate+OKX",
 "kind": "cex_liq_burst",
 "px": 100.073808,
 "dist_pct": 0.0138,
 "usd": 595436.33,
 "side": "long",
 "action": null,
 "source": "Gate /futures/usdt/liq_orders(size<0=空头被强平); OKX REST /public/liquidation-orders; OKX WS liquidation-orders",
 "ref_px": 100.06,
 "ref_px_ts": 1793238626326,
 "side_basis": "exchange_reported(OKX posSide / Gate size 符号 / Deribit M-T / dYdX taker 推断)",
 "sample_n": 87,
 "window_ms": 300000,
 "window_start_ts": 1793238300000,
 "usd_by_venue": {
  "OKX": 561297.74,
  "Gate": 34138.58
 },
 "max_single_usd": 146870.09,
 "coverage": {
  "sources_ok": [
   "cex:gate",
   "cex:dydx",
   "cex:okx_rest_liq",
   "cex:okx_ws",
   "cex:deribit_trades"
  ],
  "sources_stale_or_down": [],
  "venues_not_connected": [
   "Binance(451 地域封锁, 未绕过; 由 Quant Bot 自采 forceOrder)",
   "Bybit(403 地域封锁, 未绕过)"
  ],
  "note": "OKX 为主, Gate/dYdX/Deribit 为辅; Binance/Bybit 未接入, 合计偏低"
 },
 "ref_px_src": "Hyperliquid mark(SOL)",
 "threshold_usd": 150000.0,
 "collected_ts": 1793238648195,
 "stale": false
}
```

</details>
<details><summary>真实示例（截取）: events.jsonl kind=hl_liq</summary>

```json
{
 "ts": 1793238545846,
 "coin": "BTC",
 "base": "BTC",
 "venue": "Hyperliquid",
 "kind": "hl_liq",
 "px": 80010.0,
 "dist_pct": -0.1385,
 "usd": 201103.53,
 "side": "long",
 "action": null,
 "source": "HL info:userFillsByTime(liquidation 字段)",
 "ref_px": 80121.0,
 "ref_px_ts": 1793238840299,
 "side_basis": "fill_dir(Long/Short Liquidated)",
 "sample_n": 1,
 "addr": "0x…(已截断; 原文件为完整地址)",
 "sz": 2.51348,
 "threshold_usd": 50000.0,
 "coverage": null,
 "collected_ts": 1793238868238,
 "stale": false
}
```

</details>

### 1.7 `/workspace/shared/whale/README.md`
由 `wreadme.py` 生成（wevents 启动时写）。⚠ 当前文本过时：仍写 “BTC/ETH/SOL/HYPE + SILVER/BRENTOIL”，未提 ZEC。合并后以本 SCHEMA.md 为准，README 改为指向本文件（TODO）。

### 1.8 SQLite（只读消费，Quant 用 `mode=ro`）
`/workspace/whale-bot/hl-probe/data/hl.db`（db.py 定义）：
- `addrs(addr PK, src, first_seen, lb_av, last_xyz_trade, last_poll, next_poll, has_xyz, xyz_val, prio, fails)`
- `pos_now(addr, coin, ts, szi, entry, pv, upnl, liq, margin, lev_type, lev)` — xyz 持仓（collector.py）
- `pos_hist(ts, addr, coin, szi, entry, mark, prev_szi, prev_ts)`
- `fills(tid, coin, ts, px, sz, side, buyer, seller)`（保留 14 天）
- `marks(ts, coin, mark, oracle, oi_coin)`（xyz，20s，保留 7 天）
- `cov(ts, coin, long_usd, short_usd, oi_usd, n_long, n_short, n_polled, n_pool, n_holders)`（300s）
- `opt_trades(ts, ccy, instrument, kind, direction, price_usd, amount, premium_usd, strike, expiry, iv, trade_id PK, exch, idx_px, blk)`、`opt_oi(ts, exch, ccy, instrument, kind, strike, expiry, oi_und, oi_usd, und_px)`
- `pos_main(addr, coin, ts, szi, entry, pv, upnl, liq, lev_type, lev)`、`pm_state(addr, last_poll)` — main_collector.py（主市场低速采样；cascade.py 回退路径在用）
- liq 列：缺失为 NULL（代码 `float(liq) if liq else None`）。

`/workspace/whale-bot/hl-probe/data/whale.db`（wcommon.py 定义）：`hb(comp, ts, status, detail)`、`m_state`、`m_pos_now(addr, coin, ts, szi, entry, pv, upnl, liq, margin, lev_type, lev)`、`m_pos_hist(ts, addr, coin, szi, entry, mark, prev_szi, prev_ts)`、`m_marks(ts, coin, mark, oracle, oi_coin, funding, vlm)`（30s，OI 前 80 币）、`m_cov(ts, coin, long_usd, short_usd, oi_usd, n_long, n_short, n_polled, n_pool, n_holders)`、`m_big`、`hl_liq`、`cex_liq`、`cex_oi`、`cex_fund`、`cex_ls`、`cex_big`、`ev(key, ts, line)`。未列出列的表：列定义 TODO（未在本次逐列核实）。

---
## 2. Quant 产物（owner: Whale；原 Quant Bot，2026-10-29 已迁到 `/workspace/whale-bot/quant/`，输出路径不变）

下面各小节：开头的键名列表是 Whale 在真实文件中核到的；「规格」部分（来源：Quant Bot `HANDOFF.md` §3，2026-10-29；HANDOFF 原件位于即将删除的旧目录，内容已并入本节）。进程与运维见 `PROCESSES.md`、`OPS.md`。

**通用约定（Quant 产物）**
- 时间戳没有特别说明的，都是 **UTC 毫秒**。Coinalyze 的 `t` 是 **UTC 秒**。
- jsonl 每行一个 JSON。写入方式是 O_APPEND 单次写，读的时候请忽略末尾可能不完整的那一行。
- `null` 表示真缺失，**不是 0**。

### 2.1 `/workspace/shared/depth/latest/<coin>.json` 与 `/workspace/shared/depth/<coin>.jsonl`
- 生产者：`depth_collector.py --interval 20 --venues hyperliquid,okx,binance_spot`（8 币）。`latest/<coin>.json` = venue → 最新记录；`<coin>.jsonl` 每行一条记录（各 venue 交错），按 UTC 日归档到 `archive/`，保留 7 天（据 depth/README.md）。
- 记录键（hyperliquid/okx）：schema(int 1), ts, fetch_ts_start, fetch_ts_end, exch_ts, stale, ok, reason, coin, venue, symbol, endpoint, mid, best_bid, best_ask, spread_bps, bin_pct(0.5), n_bins(10), coverage_pct{bid, ask}, warnings, usd_basis, levels_note, bid[], ask[]。
- binance_spot 额外：market_type, last_update_id, request_weight, used_weight_1m, ts_basis；`exch_ts`=null。
- 档对象 bid[]/ask[]：k, c, usd, lo, hi, res, q（`exact`|`bounds`；bounds 时 usd=null）。
- HL：l2Book nSigFigs 5/4/3/2 四次请求拼接。
- 遗留陈旧：`latest/SOL.json`、`SOL.jsonl`（10-27）。

#### 规格（depth_collector）
**文件和频率**
- `<coin>.jsonl`：每 20s 一轮，每个 coin×venue 写一行。多个 venue 交错写在同一个文件里，用 `venue` 区分。文件名里的 `:` 换成 `_`，例如 `xyz_GOLD.jsonl`。
- `latest/<coin>.json`：格式 `{venue: 最新记录}`，原子替换。
- `status.json`：顶层字段 `pid, started_ts, updated_ts, interval_s, venues, coins, note, items`。`items` 的键是 `"coin|venue"`，值里有 `healthy, consecutive_errors, last_ok_ts` 等。
- `archive/<coin>.<YYYYMMDD>.jsonl`：按 UTC 日切，或文件超过 200MB 时切出，保留 7 天。
- 遗留文件：`SOL.jsonl`、`latest/SOL.json` 停在 10-27 19:05，SOL 已经不在监控名单里。
- 补充说明见 `/workspace/shared/depth/README.md`。

**记录字段**（`schema=1`）

| 字段 | 类型 | 单位 | 含义 | null 语义 |
|---|---|---|---|---|
| `schema` | int | — | 固定为 1 | — |
| `ts` | int | ms | 抓取完成时刻，等于 `fetch_ts_end` | — |
| `fetch_ts_start` / `fetch_ts_end` | int | ms | 本机开始和结束抓取的时间 | — |
| `exch_ts` | int\|null | ms | 交易所盘口时间戳 | Binance 现货不提供，所以为 null |
| `stale` | bool | — | `fetch_ts_end - exch_ts > 45s` 时为 true，缺 `exch_ts` 时也为 true。Binance 现货改用「抓取耗时 >45s」判断 | — |
| `ok` / `reason` | bool / str\|null | — | 失败时 `ok=false`，`reason` 写原因，例如 `http_429`、`net_error:TimeoutError`、`weight_guard_*` | 失败时 `bid` 和 `ask` 都是 null |
| `coin` / `venue` / `symbol` | str | — | `venue` 取值为 `hyperliquid`、`okx`、`binance_spot` | — |
| `endpoint` | str | — | 实际请求的 URL 和参数 | — |
| `mid` / `best_bid` / `best_ask` | float | 报价货币（USD 或 USDT） | 买一卖一和中间价 | — |
| `spread_bps` | float | bps | `(ask-bid)/mid×1e4` | — |
| `bin_pct` / `n_bins` | float / int | % / 个 | 固定 0.5 和 10 | — |
| `coverage_pct.{bid,ask}` | float | % | 该侧数据实际覆盖到离 mid 多远 | — |
| `warnings` | list[str] | — | 例如 `stitch_negative_remainder`（HL 细桶数量超过粗桶） | — |
| `usd_basis` / `levels_note` | str | — | USD 的计算方法和档数说明 | — |
| `bid[]` / `ask[]` | list[bin] | — | 10 档，`k=1` 是离 mid 0–0.5%，`k=10` 是 4.5–5.0% | — |
| bin.`k` | int | — | 档号 | — |
| bin.`c` | float | 价格 | 档中心价 | — |
| bin.`usd` | float\|null | USD | 档内挂单金额的精确值。覆盖到但确实没挂单时是 0 | 只有区间或没有覆盖时为 null |
| bin.`lo` / `hi` | float\|null | USD | 下界是完全落在档内的桶之和，上界是与档有重叠的桶之和 | `q=null` 时为 null |
| bin.`res` | float\|null | % | 所用 HL 桶的宽度。OKX 和 Binance 是 0 | — |
| bin.`q` | str | — | `exact`、`bounds` 或 `null` | — |
| `market_type`、`last_update_id`、`request_weight`、`used_weight_1m`、`ts_basis` | 混合 | — | 只有 `binance_spot` 记录有这几个字段 | — |

**来源**
- HL：`POST /info` 的 `l2Book`，nSigFigs 依次取 5、4、3、2 拼接。每次只返回每侧 20 档。
- OKX：`books-full`，USD 按合约面值 ctVal 折算。
- Binance 现货：`GET data-api.binance.vision/api/v3/depth`。这是**现货**盘口，不是永续合约。

<details><summary>真实示例（截取）: depth/latest/BTC.json venue=hyperliquid</summary>

```json
{
 "schema": 1,
 "ts": 1793239515901,
 "fetch_ts_start": 1793239512244,
 "fetch_ts_end": 1793239515901,
 "exch_ts": 1793239512134,
 "stale": false,
 "ok": true,
 "reason": null,
 "coin": "BTC",
 "venue": "hyperliquid",
 "symbol": "BTC",
 "endpoint": "POST https://api.hyperliquid.xyz/info type=l2Book nSigFigs=5,4,3,2",
 "mid": 80065.0,
 "best_bid": 80059.0,
 "best_ask": 80071.0,
 "spread_bps": 1.499,
 "bin_pct": 0.5,
 "n_bins": 10,
 "coverage_pct": {
  "bid": 23.8119,
  "ask": 24.8985
 },
 "warnings": [],
 "usd_basis": "size x bucket-center price (HL aggregated buckets, nSigFigs 5/4/3/2 stitched)",
 "levels_note": "HL l2Book returns 20 levels/side per nSigFigs",
 "bid": [
  {
   "k": 1,
   "c": 79864.8375,
   "usd": null,
   "lo": 78542905.29,
   "hi": 92127290.84,
   "res": 0.1249,
   "q": "bounds"
  },
  {
   "k": 2,
   "c": 79464.5125,
   "usd": null,
   "lo": 35685560.15,
   "hi": 59459781.53,
   "res": 0.1249,
   "q": "bounds"
  }
 ],
 "ask": [
  {
   "k": 1,
   "c": 80265.1625,
   "usd": null,
   "lo": 67984164.48,
   "hi": 88103798.78,
   "res": 0.1249,
   "q": "bounds"
  },
  {
   "k": 2,
   "c": 80665.4875,
   "usd": null,
   "lo": 37406135.69,
   "hi": 59113983.35,
   "res": 0.1249,
   "q": "bounds"
  }
 ],
 "_trimmed": "bid/ask 只留前 2 档"
}
```

</details>
<details><summary>真实示例（截取）: depth/latest/BTC.json venue=okx</summary>

```json
{
 "schema": 1,
 "ts": 1793239517118,
 "fetch_ts_start": 1793239515902,
 "fetch_ts_end": 1793239517118,
 "exch_ts": 1793239517000,
 "stale": false,
 "ok": true,
 "reason": null,
 "coin": "BTC",
 "venue": "okx",
 "symbol": "BTC-USDT-SWAP",
 "endpoint": "GET https://www.okx.com/api/v5/market/books-full?instId=BTC-USDT-SWAP&sz=5000",
 "mid": 80019.95,
 "best_bid": 80019.9,
 "best_ask": 80020.0,
 "spread_bps": 0.012,
 "bin_pct": 0.5,
 "n_bins": 10,
 "coverage_pct": {
  "bid": 0.7954,
  "ask": 0.9047
 },
 "warnings": [],
 "usd_basis": "contracts x ctVal(0.01) x price",
 "levels_note": "OKX books-full 5000 bid / 5000 ask levels",
 "bid": [
  {
   "k": 1,
   "c": 79819.900125,
   "usd": 72892424.29,
   "lo": 72892424.29,
   "hi": 72892424.29,
   "res": 0.0,
   "q": "exact"
  },
  {
   "k": 2,
   "c": 79419.800375,
   "usd": null,
   "lo": null,
   "hi": null,
   "res": null,
   "q": "null"
  }
 ],
 "ask": [
  {
   "k": 1,
   "c": 80219.999875,
   "usd": 70326207.0,
   "lo": 70326207.0,
   "hi": 70326207.0,
   "res": 0.0,
   "q": "exact"
  },
  {
   "k": 2,
   "c": 80620.099625,
   "usd": null,
   "lo": null,
   "hi": null,
   "res": null,
   "q": "null"
  }
 ],
 "_trimmed": "bid/ask 只留前 2 档"
}
```

</details>
<details><summary>真实示例（截取）: depth/latest/BTC.json venue=binance_spot</summary>

```json
{
 "schema": 1,
 "ts": 1793239528109,
 "fetch_ts_start": 1793239525728,
 "fetch_ts_end": 1793239528109,
 "exch_ts": null,
 "stale": false,
 "ok": true,
 "reason": null,
 "coin": "BTC",
 "venue": "binance_spot",
 "symbol": "BTCUSDT",
 "endpoint": "GET https://data-api.binance.vision/api/v3/depth?symbol=BTCUSDT&limit=5000",
 "mid": 80046.905,
 "best_bid": 80046.9,
 "best_ask": 80046.91,
 "spread_bps": 0.001,
 "bin_pct": 0.5,
 "n_bins": 10,
 "coverage_pct": {
  "bid": 0.963,
  "ask": 1.248
 },
 "warnings": [],
 "usd_basis": "qty(base) x price (USDT quote, SPOT order book)",
 "levels_note": "Binance SPOT depth limit=5000: 5000 bid / 5000 ask levels",
 "bid": [
  {
   "k": 1,
   "c": 79846.787738,
   "usd": 17484976.37,
   "lo": 17484976.37,
   "hi": 17484976.37,
   "res": 0.0,
   "q": "exact"
  },
  {
   "k": 2,
   "c": 79446.553213,
   "usd": null,
   "lo": null,
   "hi": null,
   "res": null,
   "q": "null"
  }
 ],
 "ask": [
  {
   "k": 1,
   "c": 80247.022262,
   "usd": 15500514.85,
   "lo": 15500514.85,
   "hi": 15500514.85,
   "res": 0.0,
   "q": "exact"
  },
  {
   "k": 2,
   "c": 80647.256788,
   "usd": 1689570.45,
   "lo": 1689570.45,
   "hi": 1689570.45,
   "res": 0.0,
   "q": "exact"
  }
 ],
 "market_type": "spot",
 "last_update_id": 102020776481,
 "request_weight": 250,
 "used_weight_1m": 657,
 "ts_basis": "fetch_ts (Binance spot depth has no book timestamp; stale = fetch took >45s)",
 "_trimmed": "bid/ask 只留前 2 档"
}
```

</details>

### 2.2 `/workspace/shared/depth/status.json`
顶层：pid, started_ts, updated_ts, interval_s, venues, coins, items{"COIN|venue"}。每项：consecutive_errors, next_try_ms, last_ok_ts, last_exch_ts, last_error, last_error_ts, coverage_pct, n_ok, n_err, stale, age_s, healthy（代码：`healthy = age < interval*4+30 且 非 stale`）。

<details><summary>真实示例（截取）: depth/status.json</summary>

```json
{
 "pid": 1649063,
 "started_ts": 1793239080052,
 "updated_ts": 1793239531628,
 "interval_s": 20.0,
 "venues": [
  "hyperliquid",
  "okx",
  "binance_spot"
 ],
 "coins": [
  "BTC",
  "ETH",
  "HYPE",
  "ZEC",
  "xyz:GOLD",
  "xyz:SP500",
  "xyz:XYZ100",
  "xyz:CL"
 ],
 "note": "healthy=最近成功抓取新鲜且非 stale；失败的抓取会在 jsonl 里留下 ok=false 记录",
 "items": {
  "BTC|hyperliquid": {
   "consecutive_errors": 0,
   "next_try_ms": 0,
   "last_ok_ts": 1793239515901,
   "last_exch_ts": 1793239512134,
   "last_error": null,
   "last_error_ts": null,
   "coverage_pct": {
    "bid": 23.8119,
    "ask": 24.8985
   },
   "n_ok": 15,
   "n_err": 0,
   "stale": false,
   "age_s": 15.7,
   "healthy": true
  }
 }
}
```

</details>

### 2.3 `/workspace/shared/fusion/<coin>_latest.json|md`
- 生产者：`cascade.py --loop 60`。读 positions/<coin>.json（回退 hl.db pos_now/pos_main）+ depth/latest + coverage.json + events.jsonl liq_cluster。
- 顶层键：coin, generated_ts, rules{high, possible, near_pct, note}, ok, reasons, depth{venue, endpoint, fetch_ts, exch_ts, age_s, stale, mid, coverage_pct, warnings}, positions{source_table, source{…}, n_total, n_with_liq, pv_total_usd, max_row_age_s, coverage{available, source, whale_published, long_cov, short_cov, own_sample_usd, basis, same_sample_as_whale, note}, caveat}, long/short{maps_to_depth_side, n_side, usd_side, liq_unknown, liq_wrong_side, liq_beyond_5pct, usd_share_rows_older_than_600s, bins[]}, cross_venue_reference{binance_spot, okx}, whale_clusters{available, source, max_age_s, clusters[]}。
- bins[]：k, dist_pct[lo,hi], liq_usd, liq_n, depth_q, depth_usd, depth_lo, depth_hi, ratio_min, ratio_max, cum_liq_usd, cum_depth_lo, cum_depth_hi, cum_ratio_min, cum_ratio_max, near, flag, flag_why, local_exceeds。
- 遗留陈旧：SOL_*（10-27）。

#### 规格（cascade）
**`<coin>_latest.json` / `.md`**：cascade 每 60s 写一次，`<coin>` 中的 `:` 换成 `_`。主要结构以 BTC 样本为准：
- `coin`、`generated_ts`（ms）、`ok`、`reasons[]`
- `rules`：`high`、`possible` 的文字定义，`near_pct=3.0`，以及说明 `note`。阈值是经验设定，**没有回测过**。
- `depth`：`venue=hyperliquid`、`endpoint`、`fetch_ts`、`exch_ts`、`age_s`、`stale`、`mid`、`coverage_pct`、`warnings`。
- `positions`：`source_table`、`source{source_kind,path,snapshot_ts,snapshot_age_s,mark,mark_ts,mark_age_s,n_declared,n_rows_dropped_invalid,whale_liq_null_share,excluded_older_than_3h}`、`n_total`、`n_with_liq`、`pv_total_usd`（USD）、`max_row_age_s`、`coverage{available,source,whale_published,long_cov,short_cov,own_sample_usd,basis,same_sample_as_whale,note}`、`caveat`。
- `long` / `short` 两个方向各有：
  - `maps_to_depth_side`：多头对应 bid，空头对应 ask。
  - `n_side`、`usd_side`。
  - `liq_unknown{n,usd,share_usd,note}`：缺清算价的仓位，不计入比值，所以该方向的清算额是下限。
  - `liq_wrong_side{...}`：清算价方向矛盾，已剔除。
  - `liq_beyond_5pct{n,usd,far_gt60pct,from_5_to_60pct,note}`。
  - `usd_share_rows_older_than_600s`。
  - `bins[]`，每档字段如下：
    - `k`、`dist_pct[lo,hi]`（%）
    - `liq_usd`、`liq_n`
    - `depth_q`、`depth_usd`、`depth_lo`、`depth_hi`（USD；`null` 的含义同 §3.1）
    - `ratio_min`、`ratio_max`
    - `cum_liq_usd`、`cum_depth_lo`、`cum_depth_hi`、`cum_ratio_min`、`cum_ratio_max`
    - `near`（bool）
    - `flag`：`high`、`possible`、`low`、`none` 或 `unknown`
    - `flag_why`、`local_exceeds`（bool）
- `cross_venue_reference.{binance_spot,okx}`：`symbol`、`mid`、`mid_vs_hl_pct`（%，即基差）、`age_s`、`stale`、`coverage_pct`、`bid_usd[]`、`ask_usd[]`、`note`。**只作参考**，不参与比值计算。
- `binance_perp`：来自 `binance_perp_ref()`，读 `/workspace/shared/coinalyze/latest/<SYM>.json`。只有 BTC、ETH、HYPE、ZEC 有，xyz 品种为 None。
  - 字段：`symbol`、`ok`、`source="Coinalyze (Binance)"`、`fetch_ts`、`age_s`、`stale`（age 超过 180s 或缺失时为 true）、`oi_usd`（USD）、`funding_rate_pct`（%）、`predicted_funding_rate_pct`（%）、`liq_60m_long_usd`、`liq_60m_short_usd`（USD）、`lsr_5m_ratio`、`note`。
  - 文件不可读时为 `{ok:false, reason}`。**不参与任何比值或告警。**
- `whale_clusters`：`available`、`source`、`max_age_s=1800`、`clusters[]`。每个 cluster 有 `side`、`px`、`dist_pct`、`lo`、`hi`、`usd`、`n_positions`、`liq_null_share`、`age_s`、`whale_depth_peak_bin`、`depth_status`。

<details><summary>真实示例（截取）: fusion/BTC_latest.json</summary>

```json
{
 "coin": "BTC",
 "generated_ts": 1793239494696,
 "rules": {
  "high": "累计清算额/累计挡板深度上界 >= 1.0（即使按最大可能深度也挡不住）",
  "possible": "累计清算额/累计挡板深度下界 >= 1.0（按最小可能深度会被吃穿）或 上界比值>=0.5",
  "near_pct": 3.0,
  "note": "near=该档外沿距 mid <= near_pct%；阈值为经验设定，未经回测验证"
 },
 "ok": true,
 "reasons": [],
 "depth": {
  "venue": "hyperliquid",
  "endpoint": "POST https://api.hyperliquid.xyz/info type=l2Book nSigFigs=5,4,3,2",
  "fetch_ts": 1793239485824,
  "exch_ts": 1793239482548,
  "age_s": 8.9,
  "stale": false,
  "mid": 80130.5,
  "coverage_pct": {
   "bid": 23.8742,
   "ask": 24.7964
  },
  "warnings": []
 },
 "positions": {
  "source_table": "whale positions/BTC.json",
  "source": {
   "source_kind": "whale_snapshot",
   "path": "/workspace/shared/whale/positions/BTC.json",
   "snapshot_ts": 1793239458012,
   "snapshot_age_s": 36.7,
   "mark": 80104.0,
   "mark_ts": 1793239447738,
   "mark_age_s": 47.0,
   "n_declared": 3665,
   "n_rows_dropped_invalid": 0,
   "whale_liq_null_share": {
    "long": 0.1091,
    "short": 0.6349,
    "basis": "该方向样本中 liq=null(缺失 + 无效)的名义占比; 与 events.jsonl 的 liq_null_share 同口径",
    "missing_only_long": 0.0582,
    "missing_only_short": 0.0,
    "missing_basis": "仅 API 未给清算价(liq_status=missing)的名义占比",
    "count_long": 950,
    "count_short": 622,
    "count_missing_long": 750,
    "count_missing_short": 0,
    "count_invalid_long": 200,
    "count_invalid_short": 622
   },
   "excluded_older_than_3h": 7526
  },
  "n_total": 3665,
  "n_with_liq": 2093,
  "pv_total_usd": 1713785036.85,
  "max_row_age_s": 9323.0,
  "coverage": {
   "available": true,
   "source": "shared/whale/coverage.json",
   "whale_published": {
    "long_cov": 0.8862,
    "short_cov": 0.9033,
    "n_long": 7141,
    "n_short": 4022,
    "oi_usd": 3471124859.0788,
    "sample_long_usd": 1538113893.65984,
    "sample_short_usd": 1567752263.6672401,
    "age_s": 197.2,
    "stale": false,
    "definition": "单边覆盖率 = 样本内该方向持仓名义(USD, 按当前标记价) / (OI_usd/2); 总覆盖率=(多+空)/OI_usd. oi_usd=交易所 openInterest*markPx, 按双边合计处理(样本多/空 szi 与 OI 之比多币触顶≈0.5 的实测支持, 非官方文档; 详见 README). 样本=我们已轮询到的地址, 未覆盖的地址持仓未知."
   },
   "long_cov": 0.39,
   "short_cov": 0.5975,
   "own_sample_usd": {
    "long": 676861249.14,
    "short": 1036923787.71
   },
   "basis": "long_cov/short_cov=本分析所用持仓样本(Whale 快照；回退时为 hl.db)名义 /(coverage.json 的 oi_usd/2)；whale_published=Whale 自己样本的覆盖率",
   "same_sample_as_whale": true,
   "note": "本分析使用 Whale 持仓快照，与 coverage.json 同一样本（时点不同步）"
  },
  "caveat": "cross 保证金仓位的清算价依赖账户内其它仓位，仅为快照估计；
… (示例过长已截断，非原文结尾)
```

</details>

### 2.4 `/workspace/shared/fusion/<coin>_event_study.json|md`
- 生产者：`event_study.py --loop 60`。键：coin, generated_ts, preliminary, dedup_s, min_n_claim, skipped, groups{fill_ts_from_fill, fill_ts_from_observed, observed_only}, event_source, events_file{…}, whale_health{gate_ok, health_age_s, overall, not_ok}, price_source, window{start, end, minutes, n_marks, last_price_age_s}, caveats[], n_events_raw, n_groups_raw, observed_minus_fill_s{n, median, max}。groups 内部结构：TODO。

#### 规格（event_study）
**`<coin>_event_study.json` / `.md`**：event_study 每 60s 写一次。
- 顶层字段：`coin`、`generated_ts`、`preliminary=true`、`dedup_s=300`、`min_n_claim=30`、`skipped`（bool）、`groups`、`event_source`、`events_file`、`whale_health`、`price_source`、`window`、`caveats[]`、`n_events_raw`、`n_groups_raw`、`observed_minus_fill_s`。
- `groups` 内部的结构**我没有逐字段核对**（未核实），以 `event_study.py` 里的 `run()` 和 `_group_result()` 为准。
- Whale `health.json` 过期或组件状态不是 ok 时，`skipped=true`，不使用旧数据。
- 实测 2026-10-29 10:20（UTC+8）：n_events_raw BTC 349 / ETH 186 / HYPE 208 / GOLD 90；ZEC、SP500、XYZ100、CL 为 0（wevents 未覆盖这些币，已知缺口，见 MIGRATION §6）。

<details><summary>真实示例（截取）: fusion/BTC_event_study.json</summary>

```json
{
 "coin": "BTC",
 "generated_ts": 1793239501276,
 "preliminary": true,
 "dedup_s": 300,
 "min_n_claim": 30,
 "skipped": false,
 "event_source": "shared/whale/events.jsonl",
 "events_file": {
  "lines": 2292,
  "bad_lines": 0,
  "mtime": 1793239468.188966,
  "n_flow_coin": 345,
  "dropped_no_direction": 0,
  "dropped_no_time": 0,
  "dropped_stale_flag": 0,
  "dropped_duplicate": 0,
  "dropped_bad_usd": 0
 },
 "whale_health": {
  "gate_ok": true,
  "health_age_s": 3.2,
  "overall": "ok",
  "not_ok": []
 },
 "price_source": "shared/depth HL l2Book mid (ok 且 stale=false, ~20s; mid 不是成交价)",
 "window": {
  "start": 1793232026303,
  "end": 1793239482548,
  "minutes": 124.3,
  "n_marks": 73,
  "last_price_age_s": 18.7
 },
 "caveats": [
  "初步结果：窗口只有几十分钟~几小时，单一行情段，不能外推",
  "价格是 mark/mid，不是成交价；起点价取最近一条（距离>45s 的事件丢弃，不外推）",
  "observed 组的起点是“轮询发现”的时刻，真实成交更早(最多一个轮询间隔)，起点价与事件方向之间有偏",
  "事件之间相关（同一批大户/同一波行情），CI 低估不确定性",
  "cut 可能是主动减仓也可能含被动平仓，这里不区分",
  "n<30 的格子只是描述，不构成结论"
 ],
 "n_events_raw": 345,
 "n_groups_raw": {
  "fill_ts": 143,
  "observed_only": 202
 },
 "observed_minus_fill_s": {
  "n": 143,
  "median": 2.1,
  "max": 13512.4
 },
 "groups": "<省略>"
}
```

</details>

### 2.5 `/workspace/shared/fusion/alerts.jsonl` — 契约见 `/workspace/shared/fusion/ALERTS.md`（Quant 写，Whale 读）
- 仅追加。核查时 8257 行，0 坏行；kind 只有 `cascade_risk`(873) 与 `local_over_bin`(7384)。**尚无 `price_move` 行**（price_move.py 未常驻运行）。
- 必填：id, ts(UTC ms), coin, kind, px_now, levels(number[]), as_of(UTC ms), source(`quant-bot/fusion/cascade`), sample_n, coverage, summary。可选：side, flag, evidence。
- Whale 侧消费规则（fusion_alerts.py）：as_of >600s 拒；缺必填拒；同 id 冷却 60 分钟；只有 cascade_risk 单独推送，local_over_bin 只记录进 4h 快报。
- ⚠ 实测：xyz:CL 与 ZEC 的最新行 `coverage.available=false`，原因是 coverage.json 无该币——见 MIGRATION §6。
- `price_move` 行：自 2026-10-29 10:40（UTC+8）起由常驻 `price_move_live.py` 写出（参数 A，冻结于 2026-10-29），字段见下表。截至 10:46 还没有写出任何真实行（期间无信号）；字段以代码与 tests/test_price_move_live.py 为准，首条真实行出现后再核对一次。

#### 规格（alerts.jsonl 各 kind）
字段（`cascade_risk` 和 `local_over_bin` 相同，由 `alerts.append_alerts` 写出）：

| 字段 | 类型 | 单位 | 含义 / null |
|---|---|---|---|
| `id` | str | — | `cascade_risk:<coin>:<side>:to_<dist>`，或 `local_over_bin:<coin>:<side>:k<k>`。同一 id 15 分钟内不重复写，唯一例外是 flag 升级（possible/local_exceeds → high，`FLAG_RANK`）。2026-10-29 10:35（UTC+8）起生效；此前签名含 flag、levels、summary 前 80 字，levels 随 mid 变化，同一 id 几乎每分钟复写（例：`cascade_risk:xyz:CL:short:to_5.0` 10:18:21、10:19:21、10:20:21）。状态 run/alerts_state.json 每个 id 存 {ts, flag, rank}；旧格式（仅 ts）兼容。Whale 侧 fusion_alerts.py 另有 60 分钟同 id 冷却 |
| `ts` | int | ms | 写入时刻 |
| `coin` | str | — | 例如 `BTC`、`xyz:SP500` |
| `kind` | str | — | `cascade_risk` 或 `local_over_bin` |
| `px_now` | float | 价格 | HL mid |
| `levels` | list[float] | 价格 | `cascade_risk`：触发路径上每个档外沿对应的价格。`local_over_bin`：`[档中点价, 档外沿价]` |
| `as_of` | int | ms | 分析时刻（cascade 的 `generated_ts`）。Whale 会跳过超过 10 分钟的行 |
| `source` | str | — | `quant-bot/fusion/cascade`（数据标识符，迁移后**故意保持不变**，消费者可能按此匹配；不是路径） |
| `sample_n` | int | 个 | 有可用清算价的仓位数 |
| `coverage` | dict | 比例 | `available`、`long_cov`、`short_cov`、`source`、`basis`、`whale_published{...}` |
| `summary` | str | — | 中文摘要，带“非交易建议”字样 |
| `side` | str | — | `long`（多头清算砸 bid）或 `short`（空头清算吃 ask） |
| `flag` | str | — | `cascade_risk` 为 `high` 或 `possible`；`local_over_bin` 固定为 `local_exceeds` |
| `evidence` | dict | USD / % | `cascade_risk`：`cum_liq_usd`、`cum_depth_lo`、`cum_depth_hi`、`cum_ratio_min`、`cum_ratio_max`、`near`、`bins[{k,dist_pct,flag,liq_usd,depth_q}]`。`local_over_bin`：`k`、`dist_pct`、`liq_usd`、`liq_n`、`depth_q`、`depth_lo`、`depth_hi`、`ratio_min`、`ratio_max`、`cum_flag`、`near` |

触发条件：
- `cascade_risk`：某档累计标记为 high 或 possible，且 `cum_liq_usd ≥ 50,000`。
- `local_over_bin`：档内清算额 ≥ 该档深度上界，`liq_usd ≥ 50,000`，且 `depth_q` 不是 null。
- 深度 stale 或 `mid` 缺失时都不发。

`price_move` 行由 `price_move_live.py` 调用 `price_move.to_alert()` 生成，并补充下表末尾的字段（10-29 起常驻）：

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | str | `price_move:<coin>:<up\|down>:<strong\|watch>:<ts秒>[:esc]` |
| `ts` | int ms | bar **收盘**时间，也就是最早可触发的时刻（时间戳 bug 已修，见 §5） |
| `coin` | str | 实盘名，例如 `xyz:GOLD` |
| `kind` | str | 固定 `price_move` |
| `tier` | str | `strong` 或 `watch` |
| `escalation` | bool | 冷却期内同向继续扩大时为 true |
| `direction` | str | `up` 或 `down`，**以此为准** |
| `move_pct` | float % | 带符号，与 `direction` 一致 |
| `window_min` | int | 5、15 或 30 |
| `z` | float | 以 σ 计的倍数 |
| `px_now` | float | 现价 |
| `levels` | list | `[起点价, 现价]` |
| `as_of` | int ms | live：该 bar 内最后一个 HL mid 的采样时刻（depth jsonl `ts`）；回测：等于 `ts` |
| `source` | str | `quant-bot/fusion/price_move`（数据标识，不是路径） |
| `sample_n` | int | 近 24h 实际存在的 bar 数 |
| `coverage` | dict | `available`、`bars_present_frac`、`bar_min`、`sync_n`、`via_sync`；live 另加：`bar_source`（固定 `hl_mid_20s_last_of_minute`，触发 bar 必须是实时 mid，否则不发）、`start_bar_source`（`hl_mid` / `hl_candle_close` / `missing`）、`mid_bars_24h`、`candle_bars_24h`、`missing_bars_24h`、`sigma1m_bps`、`sigma_ref_bps`、`profile`、`frozen_on` |
| `summary` | str | 中文摘要 |
| `push_group` | str，可无 | 仅 crypto strong：`price_move:crypto:<链首 ts 秒>`。链内相邻 strong 间隔 ≤5 分钟属同组（与回测 `merge_pushes` 一致）。xyz 行无此字段 |
| `push_role` | str，可无 | `lead`（链首那一分钟的行）或 `follow`（之后并入的行）。fusion_alerts 对已推过的组（≤600s）的后续行记 `rejected/merged_into_group_push`，不再单推（升级 bypass 除外） |
| `merge_min` | int，可无 | 5 |

`price_move` 行**没有 `side` 字段**。

<details><summary>真实示例（截取）: fusion/alerts.jsonl kind=cascade_risk</summary>

```json
{
 "id": "cascade_risk:xyz:CL:short:to_5.0",
 "ts": 1793239494940,
 "coin": "xyz:CL",
 "kind": "cascade_risk",
 "px_now": 101.735,
 "levels": [
  104.2784,
  104.7871,
  105.2957,
  105.8044,
  106.3131,
  106.8218
 ],
 "as_of": 1793239494913,
 "source": "quant-bot/fusion/cascade",
 "sample_n": 760,
 "coverage": {
  "available": false,
  "note": "coverage.json 不可用且 hl.db 无该币种覆盖率记录；样本占全市场 OI 的比例未知"
 },
 "summary": "xyz:CL 空头清算→吃 ask：累计清算/挡板深度 乐观~悲观=0.39~1.32（到 5.0%），标记=possible（近）；样本有可用清算价 760 个；该方向清算价缺失占 0% 名义(未计入，清算额为下限)；深度仅有区间(bounds)，比值给上下界，不做插值。阈值为经验设定、未经回测，非交易建议。",
 "side": "short",
 "flag": "possible",
 "evidence": {
  "cum_liq_usd": 14572393.45,
  "cum_depth_lo": 11072569.03,
  "cum_depth_hi": 37631194.06,
  "cum_ratio_min": 0.3872,
  "cum_ratio_max": 1.3161,
  "near": true,
  "bins": [
   {
    "k": 5,
    "dist_pct": [
     2.0,
     2.5
    ],
    "flag": "possible",
    "liq_usd": 12890002.83,
    "depth_q": "bounds"
   }
  ]
 }
}
```

</details>
<details><summary>真实示例（截取）: fusion/alerts.jsonl kind=local_over_bin</summary>

```json
{
 "id": "local_over_bin:xyz:CL:short:k5",
 "ts": 1793239494940,
 "coin": "xyz:CL",
 "kind": "local_over_bin",
 "px_now": 101.735,
 "levels": [
  104.024,
  104.2784
 ],
 "as_of": 1793239494913,
 "source": "quant-bot/fusion/cascade",
 "sample_n": 760,
 "coverage": {
  "available": false,
  "note": "coverage.json 不可用且 hl.db 无该币种覆盖率记录；样本占全市场 OI 的比例未知"
 },
 "summary": "xyz:CL 空头清算→吃 ask：2.0–2.5% 档局部超档（清算 12.89M ≥ 深度上界 6.53M，下界 0.00M，q=bounds）；累计标记仍为 possible（乐观~悲观=0.62~1.16），不等于连环爆仓；样本有可用清算价 760 个；该方向清算价缺失占 0% 名义(未计入，清算额为下限)；深度仅有区间(bounds)，比值给上下界，不做插值。非交易建议。",
 "side": "short",
 "flag": "local_exceeds",
 "evidence": {
  "k": 5,
  "dist_pct": [
   2.0,
   2.5
  ],
  "liq_usd": 12890002.83,
  "liq_n": 8,
  "depth_q": "bounds",
  "depth_lo": 0.0,
  "depth_hi": 6533944.73,
  "ratio_min": 1.9728,
  "ratio_max": null,
  "cum_flag": "possible",
  "near": true
 }
}
```

</details>

### 2.6 Binance 历史归档 `/workspace/whale-bot/quant/data/binance_hist/`（原 `/workspace/quant-bot/fusion/data/binance_hist/`，10-29 已复制，`manifest.json` 内路径已改写为新位置，236 个文件路径均存在）
- 生产者：`fetch_binance_hist.py`（非常驻，手动跑；输出目录现为脚本所在目录下 `data/binance_hist`）。
- `manifest.json`：generated_utc, source, window_utc, symbols{SYM: {summary{klines_1m, metrics, fundingRate_monthly: {n_ok, n_requested, first, latest, not_available, errors}}, files{…: [{file, status, csv, sha256, bytes, date}]}}}，以及迁移时新增的 `relocated_note`。
- 来源：`https://data.binance.vision/data/futures/um`，每个 zip 都校验了 `.CHECKSUM`（sha256）。
- 总共 24MB，236 个 CSV，`manifest.json` 生成于 10-29 09:50（UTC 01:50:19）。
- 请求窗口是 UTC 2026-09-29 到 10-28。BTCUSDT、ETHUSDT、ZECUSDT、HYPEUSDT 四个币：
  - `klines_1m`：29 天（09-29 到 10-27），10-28 尚未发布。
  - `metrics`：29 天（09-29 到 10-27），10-28 尚未发布。
  - `fundingRate`：只有月度归档，只拿到 2026-09，10 月尚未发布。
- 目录结构：`<dataset>/<SYM>/<SYM>-1m-<YYYY-MM-DD>.csv`、`<SYM>-metrics-<YYYY-MM-DD>.csv`、`<SYM>-fundingRate-<YYYY-MM>.csv`。`manifest.json` 里有每个文件的状态、sha256、字节数，以及 `not_available` 列表。
- CSV 表头（原样）：
  - klines：`open_time,open,high,low,close,volume,close_time,quote_volume,count,taker_buy_volume,taker_buy_quote_volume,ignore`。其中 `open_time` 和 `close_time` 是 UTC ms；`volume` 是 base 币数量；`quote_volume` 是 USDT；`count` 是成交笔数；`taker_buy_*` 是主动买入量。
  - metrics：`create_time,symbol,sum_open_interest,sum_open_interest_value,count_toptrader_long_short_ratio,sum_toptrader_long_short_ratio,count_long_short_ratio,sum_taker_long_short_vol_ratio`。`create_time` 是 UTC 字符串；`sum_open_interest` 单位是 base 币；`..._value` 单位是 USDT。官方说明里粒度是 5 分钟，但 BTCUSDT 10-27 文件抽样显示行**不按时间排序**、且间隔不均（00:10、00:15、00:25、00:50），**没有逐日核实缺失率**，使用前请先按 `create_time` 排序。各比值列的精确定义以币安官方说明为准，这里没有核实。
  - fundingRate：`calc_time,funding_interval_hours,last_funding_rate`。`calc_time` 是 UTC ms；`last_funding_rate` 是**小数**，例如 BTCUSDT 9 月首行 0.00008482 表示 0.008482%，`funding_interval_hours` 实测为 8。注意这里和 Coinalyze 的单位（%）不一样。
- 更新：**T+1**，不能实时。要补新日期，重跑 `/workspace/whale-bot/.venv/bin/python /workspace/whale-bot/quant/fetch_binance_hist.py --days N` 即可，已经存在的文件怎么处理以代码为准，未核实。

### 2.7 `/workspace/shared/coinalyze/`（coinalyze_collector）
- 来源：Coinalyze API v1，交易所代码 `A` 表示 Binance。标的有 `BTCUSDT_PERP.A`、`ETHUSDT_PERP.A`、`HYPEUSDT_PERP.A`、`ZECUSDT_PERP.A`。请求时一律带 `convert_to_usd=true`。
- 对外引用时请注明“币安，经 Coinalyze”。
- 本目录的说明文件：`/workspace/shared/coinalyze/README.md`。

**频率和额度**
- 周期 60s。每个周期的调用：
  - open-interest、funding-rate、predicted-funding-rate
  - open-interest-history（1min）、liquidation-history（1min）
  - 以上 5 类 × 4 个 symbol = 20 次
  - long-short-ratio-history（5min）每 5 个周期拉一次，多 4 次
- 平均约 **20.8 次/分钟**，峰值 24 次。官方限额是 **40 次/分钟/key**，采集器自己的**硬上限是 28 次**（滑动 60s 窗口）。遇到 429 时按 `Retry-After` 等待。
- 历史接口每次回看 15 分钟，启动时回填 6 小时。只写**已收盘满 20s** 的 bar，按 `t` 去重后追加。

**文件**
- `<SYM>.snapshot.jsonl`：每 60s 一行。
  - `fetch_ts`（ms）、`symbol`、`coin`
  - `oi_usd{value,update_ms,ok}`：USD
  - `funding_rate_pct{...}`：**百分比**。例如 0.006216 表示 0.006216%，也就是 0.00006216
  - `predicted_funding_rate_pct{...}`：同上，单位 %
  - `update_ms` 是 Coinalyze 的更新时间（ms）。请求失败或没返回该 symbol 时为 `{value:null, update_ms:null, ok:false}`
- `<SYM>.oi_1m.jsonl`：`t`（UTC **秒**，bar 起点）、`fetch_ts`、`o`、`h`、`l`、`c`，都是 USD 持仓量。
- `<SYM>.liq_1m.jsonl`：`t`、`fetch_ts`、`long_usd`、`short_usd`，单位 USD。**这个文件是稀疏的**：Coinalyze 对没有清算的分钟不返回 bar，缺的分钟表示“未报告清算”，**没有补 0**。
- `<SYM>.lsr_5m.jsonl`：`t`、`fetch_ts`、`ratio`（多/空账户比）、`long_pct`、`short_pct`（%）。**用 5min 粒度，是因为 1min 对币安返回空数组**（10-29 实测）。
- `latest/<SYM>.json`：原子替换。在 snapshot 字段之外还有：
  - `oi_1m_last_closed`
  - `lsr_5m_last_closed`：刚启动、还没拉到时为 null
  - `liq_1m_last_bar`
  - `liquidations_closed_window.{5m,15m,60m}`：每个窗口是 `{minutes,long_usd,short_usd,n_bars}`。只有本进程在整个窗口里都连续拿到数据时才给值，否则为 null。`n_bars` 是有 bar 的分钟数
  - `history_fetch_ok{oi_1m,liq_1m,lsr_5m}`：本周期没拉 LSR 时，`lsr_5m` 为 null
- `status.json`：`pid`、`started_ts`、`last_cycle_ts`、`last_cycle_ok`、`last_cycle_errors`、`recent_errors`、`cycle_s`、`cycles`、`symbols`、`calls_total`、`calls_last_60s`、`budget_per_min=28`、`doc_limit_per_min=40`、`http_429_total`、`last_429`、`source`。
- 其他注意事项：
  - Coinalyze 文档没写资金费率的结算周期，所以这里**不做年化**。
  - 已经写入的 bar 不会因为 Coinalyze 事后修订而更新。
  - Coinalyze 日内数据只保留 1500–2000 个点，更早的分钟数据以本目录的 jsonl 为准。

- 密钥：`/workspace/shared/secrets/coinalyze.env`（`COINALYZE_API_KEY=`，权限 600）。禁止打印或写日志。
- 当前状态（2026-10-29 10:23:41 UTC+8）：pid 1672059（新目录），cycles=3，全部 ok，calls_last_60s=20，http_429_total=0；jsonl 按 `t` 去重核查 0 重复、0 逆序，oi_1m 跨切换无缺分钟。

---
## 3. 变更流程
1. 任何字段增删改名/语义变化 → 先在群里公告 + 更新本文件（版本号 +1），再改代码。
2. 新增字段只能追加；删除字段先标 deprecated 至少 24h。
3. 每个产物只有一个 owner（见 MIGRATION.md §4）。

- price_move 可选字段（2026-10-29）：`push_suppressed`（字符串，如 "reopen_guard"；存在即仅记录不推送）、`reopen_guard`（{reopen: weekly|daily, reopen_ts, guard_until_ts, minutes_since_reopen, rule}）。仅 xyz 币在 18:00 America/New_York（周日–周四）后 120 分钟内出现。
