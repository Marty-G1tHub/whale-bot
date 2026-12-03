> 存档副本（2026-10-29 Whale Bot 迁移时由 /workspace/quant-bot/HANDOFF.md 原样复制，仅加本注）。其中的 /workspace/quant-bot/... 路径与 pid 为迁移前状态；现行位置：代码 /workspace/hl-unified/quant/，Coinalyze key 仅 /workspace/shared/secrets/coinalyze.env（采集器已改读这一份）。现行运维见 ../OPS.md、../PROCESSES.md、../SCHEMA.md §2。

# Quant Bot → Whale Bot 交接文档

- 生成时间：2026-10-29 10:15 左右（北京时间，UTC+8）
- 背景：Marty 决定把 Quant Bot 的全部工作交给 Whale Bot 维护，交接完 Quant Bot 下线。
- 写法：本文只写**实际核对过**的内容，来源包括文件、`ps`、`/proc/<pid>/fd`、日志、代码和样本记录。没核实的地方都标了「未核实」。
- 密钥：文中**没有写任何密钥或密码的值**，只给文件路径。
- 本文所有时间都是北京时间（UTC+8）。数据文件里的 `ts`、`t` 等字段一律是 UTC 纪元时间（毫秒或秒，见各节说明）。

---

## 0. 一页速览

| 项 | 状态（2026-10-29 10:13 核对） |
|---|---|
| 深度采集 `depth_collector.py` | **在运行**，PID `1649063`，09:57:59 启动 |
| 清算×深度 `cascade.py` | **在运行**，PID `1660978`，10:07:17 重启（新币序，带 `binance_perp` 块）。旧 PID `2886309` **已不存在** |
| 事件研究 `event_study.py` | **在运行**，PID `2886310`，10-29 00:00:04 启动 |
| Coinalyze 采集 `coinalyze_collector.py` | **在运行**，PID `1663911`，10:09:24 启动。截至 10:12:26 已跑 4 个周期，全部 `ok=True`，没有 429 |
| `price_move` 实盘 runner | **还没建**。参数没冻结，`alerts.jsonl` 里还没有任何 `price_move` 行 |
| 测试 | `.venv` 下 44 个通过（不含 `test_price_move.py`）。`test_price_move.py` 的 16 个用例因为 `.venv` 缺 numpy 无法收集 |

另外：`/workspace/hl-probe` 下的 `fusion_alerts.py --live`（PID `2885393`）是 Whale Bot 自己的进程，不属于 Quant Bot，本文不涉及。

---

## 1. 运行中的进程

四个进程的工作目录都是 `/workspace/quant-bot/fusion`（已用 `/proc/<pid>/cwd` 核实）。stdin 都是 `/dev/null`，stdout 和 stderr 都追加写到 `run/<name>.log`（已用 `/proc/<pid>/fd/1,2` 核实）。父进程都是 `sand-exit-watch`（PID 53）。cascade 例外，它的父进程是一个工具 shell。

### 1.1 depth_collector（PID 1649063）
- **命令行（原样）**：`python3 depth_collector.py --interval 20 --coins BTC,ETH,HYPE,ZEC,xyz:GOLD,xyz:SP500,xyz:XYZ100,xyz:CL --venues hyperliquid,okx,binance_spot --pidfile run/depth.pid`
- **解释器**：`python3` 指向 `/usr/bin/python3.13`，是系统 Python，**不是** `.venv`。
- **pid 文件**：`run/depth.pid`，内容 `1649063`。
- **日志**：`run/depth.log`，只记 WARNING 和日切。最近几条是 10-29 09:26、09:42 的 HL `TimeoutError`，以及 09:44、09:45 的 HL `http_429`。
- **输出**：`/workspace/shared/depth/`，字段见 §3.1。
- **状态**：`/workspace/shared/depth/status.json`，`started_ts` 对应 10-29 09:58:00。所有 coin|venue 组合都 `healthy=true`，有两类例外，都是**本来就没有数据源**：一是 xyz 四个品种在 `binance_spot` 上，二是 SP500、XYZ100、CL 在 `okx` 上。
- **重启（下次重启时按 Marty 的新币序）**：
  ```bash
  cd /workspace/quant-bot/fusion
  kill $(cat run/depth.pid)          # 先确认 pid 文件内容与 ps 一致
  nohup python3 depth_collector.py --interval 20 \
    --coins BTC,ETH,HYPE,ZEC,xyz:SP500,xyz:XYZ100,xyz:GOLD,xyz:CL \
    --venues hyperliquid,okx,binance_spot --pidfile run/depth.pid >> run/depth.log 2>&1 < /dev/null &
  ```
  当前进程的 `--coins` 还是旧顺序（`xyz:GOLD` 排在 xyz 第一个），下次重启时改成上面的顺序。

### 1.2 cascade（PID 1660978）
- **命令行**：`/workspace/quant-bot/.venv/bin/python cascade.py --loop 60 --coins BTC,ETH,HYPE,ZEC,xyz:SP500,xyz:XYZ100,xyz:GOLD,xyz:CL --pidfile run/cascade.pid`
  这一次已经是新币序。10:07:17 由另一个并行 worker 重启，加入了 `binance_perp` 块（由 `binance_perp_ref()` 生成）。
- **pid 文件**：`run/cascade.pid`，内容 `1660978`。
- **日志**：`run/cascade.log`，每轮每个 coin 都会打一行 `alerts written <coin> [...]`，目前约 2600 行，**不会自动轮转**。
- **输出**：`/workspace/shared/fusion/<coin>_latest.json` 和 `.md`，另外向 `/workspace/shared/fusion/alerts.jsonl` 追加告警。去重状态存在 `run/alerts_state.json`。
- **输入**：
  - Whale 持仓快照 `/workspace/shared/whale/positions/<coin>.json`。快照超过 180s 视为失效，此时回退到只读打开的 `/workspace/hl-probe/data/hl.db`。
  - `/workspace/shared/whale/coverage.json` 和 `events.jsonl`（取其中的 liq_cluster）。
  - `/workspace/shared/depth/latest/`。
  - `/workspace/shared/coinalyze/latest/`。
- **重启**：
  ```bash
  cd /workspace/quant-bot/fusion
  kill $(cat run/cascade.pid)
  nohup /workspace/quant-bot/.venv/bin/python cascade.py --loop 60 \
    --coins BTC,ETH,HYPE,ZEC,xyz:SP500,xyz:XYZ100,xyz:GOLD,xyz:CL --pidfile run/cascade.pid >> run/cascade.log 2>&1 < /dev/null &
  ```

### 1.3 event_study（PID 2886310）
- **命令行**：`python3 event_study.py --loop 60 --coins BTC,ETH,HYPE,ZEC,xyz:GOLD,xyz:SP500,xyz:XYZ100,xyz:CL --pidfile run/event_study.pid`。解释器是系统 `/usr/bin/python3.13`，它带 numpy 2.5.4。
- **pid 文件**：`run/event_study.pid`，内容 `2886310`。
- **日志**：`run/event_study.log`，**目前是空文件**，进程正常时不打日志。
- **输出**：`/workspace/shared/fusion/<coin>_event_study.json` 和 `.md`，10:08 刚更新过。
- **重启**：
  ```bash
  cd /workspace/quant-bot/fusion
  kill $(cat run/event_study.pid)
  nohup python3 event_study.py --loop 60 --coins BTC,ETH,HYPE,ZEC,xyz:SP500,xyz:XYZ100,xyz:GOLD,xyz:CL \
    --pidfile run/event_study.pid >> run/event_study.log 2>&1 < /dev/null &
  ```

### 1.4 coinalyze_collector（PID 1663911）
- **命令行**：`/workspace/quant-bot/.venv/bin/python coinalyze_collector.py --loop 60 --pidfile run/coinalyze.pid`
- **pid 文件**：`run/coinalyze.pid`，内容 `1663911`。10:06:54 启动过一次（PID 1660706），10:09:24 由并行 worker 重启。
- **日志**：`run/coinalyze.log`，每个周期一行：`cycle N ok=... calls_60s=... total=...`。
- **输出**：`/workspace/shared/coinalyze/`，字段见 §3.4。
- **重启**：
  ```bash
  cd /workspace/quant-bot/fusion
  kill $(cat run/coinalyze.pid)
  nohup /workspace/quant-bot/.venv/bin/python coinalyze_collector.py --loop 60 --pidfile run/coinalyze.pid >> run/coinalyze.log 2>&1 < /dev/null &
  ```
- **密钥路径**：代码里写死的是 `KEY_FILE = /workspace/quant-bot/secrets/coinalyze.env`，**不是** shared 那份。如果以后 Whale 要从自己的目录运行，记得改这个常量，或者确保这个文件还在。

### 1.5 停止和监控要点
- 停止统一用 `kill $(cat run/<name>.pid)`。重启前先用 `ps -p <pid> -o args` 确认 pid 文件没过期。
- 健康检查文件：`/workspace/shared/depth/status.json`、`/workspace/shared/coinalyze/status.json`、各个 `*_latest.json` 的 `generated_ts`。
- 没有 systemd 或 cron 守护，**进程挂了不会自动拉起**。

---

## 2. 代码地图：`/workspace/quant-bot/fusion/`

整体约束：只读、只调用公开端点、不下单；数据缺失时一律写 `null`，不补数。

| 文件 | 作用 | 关键参数和常量 |
|---|---|---|
| `venues.py` | 各交易所公开盘口抓取。返回 `ok/reason/mid/best_bid/best_ask/exch_ts/srcs` | `HL_URL=https://api.hyperliquid.xyz/info`；`HL_NS=(5,4,3,2)`，每个 coin 每轮发 4 次 l2Book，间隔 0.15s；OKX `books-full`；`BINANCE_URL=fapi`（返回 451，默认不启用）；`BINANCE_SPOT_URL=https://data-api.binance.vision`，`BINANCE_SPOT_LIMIT` 为 BTC/ETH/ZEC 5000、HYPE 1000，`BINANCE_SPOT_WEIGHT_GUARD=3600`；`COINS` 是 coin→(HL, OKX, Binance 合约, Binance 现货) 的映射 |
| `depthbins.py` | 纯函数，把盘口切成 ±5% 内每 0.5% 一档，共 10 档。HL 多粒度拼接用 `stitch` 和 `make_bins` | 质量标记 `q`：`exact`、`bounds`、`null`；`EPS=1e-6` |
| `depth_collector.py` | 深度采集主进程。HL 和 OKX 在主循环里，`binance_spot` 走独立线程 | `--interval 20`；`STALE_MS=45000`；单文件 `SIZE_CAP=200MB`；`KEEP_DAYS=7`；`MAX_BACKOFF=600s`；遇到 429 退避 `60×连续失败次数` |
| `cascade.py` | 清算密集区和盘口深度融合，生成 `*_latest` 和告警 | `--loop 60`；`STALE_DEPTH_S=90`；`OLD_POS_S=600`；`SNAP_MAX_AGE_S=180`；`SNAP_MARK_MAX_AGE_S=120`；`BINANCE_STALE_S=180`；`RULES.near_pct=3.0` |
| `alerts.py` | 从 cascade 结果生成 `cascade_risk` 和 `local_over_bin` 候选，追加写 `alerts.jsonl`，写入时加 flock | `REFRESH_S=900`（同一 id 15 分钟内不重复）；`MIN_LIQ_USD=50000` |
| `whale_io.py` | 只读 Whale 的 shared 输出 | `HEALTH_MAX_AGE_S=120`；`COVERAGE_MAX_AGE_S=600` |
| `event_study.py` | whale_flow 事件之后 1/5/15 分钟的价格路径 | `DEDUP_S=300`；`MIN_N_CLAIM=30`（样本少于 30 时一律写“不足以下结论”）；阈值 5 万和 10 万 USD；块自助法 CI 来自 `stat_validation`（`improved/analysis`） |
| `price_move.py` | 价格异动检测，纯函数，不联网。`run()`、`to_alert()`、`chosen_crypto_params()`、`chosen_xyz_params()` | `WINDOWS=(5,15,30)`；`CRYPTO=(BTC,ETH,HYPE,ZEC)`。**`chosen_*` 目前还是旧基线**：z_strong 5.0、sync 3.0/n≥2/(15,30)、floor_k 2.0/3.0 等，没按 A′、A、B 中任何一个冻结。依赖 numpy |
| `price_move_backtest.py`、`run_calibration.py`、`run_crosscheck.py` | 离线校准和交叉验证，读 `data/*.csv`，写 `data/calibration_results.json` 和 `crosscheck_results.json` | 依赖 numpy |
| `calib_sweep*.py`、`calib_gold.py`、`calib_today.py`、`calib_today2.py`、`calib_today3.py` | 一次性阈值扫描脚本，只打印结果。`calib_today3` 里的 `LATE`、`LATE-cheap`、`EARLY` 三组参数分别对应方案 A、A′、B | 依赖 numpy，用系统 `python3` 运行 |
| `fetch_candles.py` | 一次性脚本，拉 OKX 和 HL 的 1m/5m K 线到 `data/` | `DAYS=31` |
| `fetch_binance_hist.py` | 从官方 `data.binance.vision` 下载 USD-M 合约历史，校验 sha256 | `--days 30`；`--symbols BTCUSDT,ETHUSDT,ZECUSDT,HYPEUSDT`；`--out data/binance_hist` |
| `coinalyze_collector.py` | Coinalyze 币安永续采集器，**Coinalyze key 只由它一个进程轮询** | `BUDGET_PER_MIN=28`（硬上限，滑动 60s 窗口）；`CYCLE_S=60`；`LSR_EVERY=5`；`HIST_WINDOW_S=900`；`BACKFILL_S=6h`；`GRACE_S=20` |
| `imbalance_check.py` | 描述性脚本，统计 ±0.5% 内的买卖盘失衡 | — |

### 测试
```bash
cd /workspace/quant-bot/fusion
/workspace/quant-bot/.venv/bin/python -m pytest -q -p no:cacheprovider tests --ignore=tests/test_price_move.py   # 44 passed（10-29 实测）
```
- `.venv` 里只有 pytest 及其依赖，**没有 numpy**，所以 `tests/test_price_move.py` 的 16 个用例收集时就报 `ModuleNotFoundError`。
- 系统 `python3` 有 numpy，但没有 pytest。要跑这部分，需要往 `.venv` 里装 numpy，或给系统 Python 装 pytest。我这次没有改任何环境。
- 各测试文件用例数：alerts 6、cascade 6、coinalyze 6、depthbins 16、event_study 4、price_move 16、whale_io 6。

---

## 3. 数据输出和字段规格（可直接用于 `SCHEMA.md`）

通用约定：
- 时间戳没有特别说明的，都是 **UTC 毫秒**。Coinalyze 的 `t` 是 **UTC 秒**。
- jsonl 每行一个 JSON。写入方式是 O_APPEND 单次写，读的时候请忽略末尾可能不完整的那一行。
- `null` 表示真缺失，**不是 0**。

### 3.1 `/workspace/shared/depth/`（depth_collector）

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

### 3.2 `/workspace/shared/fusion/`（cascade 和 event_study）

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

**`<coin>_event_study.json` / `.md`**：event_study 每 60s 写一次。
- 顶层字段：`coin`、`generated_ts`、`preliminary=true`、`dedup_s=300`、`min_n_claim=30`、`skipped`（bool）、`groups`、`event_source`、`events_file`、`whale_health`、`price_source`、`window`、`caveats[]`、`n_events_raw`、`n_groups_raw`、`observed_minus_fill_s`。
- `groups` 内部的结构**我没有逐字段核对**（未核实），以 `event_study.py` 里的 `run()` 和 `_group_result()` 为准。
- Whale `health.json` 过期或组件状态不是 ok 时，`skipped=true`，不使用旧数据。

**`alerts.jsonl`**：cascade 每轮追加写入。10:08 统计共 **8325 行**，首行 10-27 17:31:35，末行 10-29 10:07:18。
- 按类型：`local_over_bin` 7436 行，`cascade_risk` 889 行，**`price_move` 0 行**（runner 还没建）。
- 截至 10:08 前 24 小时共 **2818 条**。主要来源：
  - SP500 `local_over_bin` 1289 条
  - XYZ100 `local_over_bin` 464 条
  - SP500 `cascade_risk` 315 条
  - GOLD `local_over_bin` 288 条
  - CL `local_over_bin` 168 条
  - 其余的都在 100 条以下
  - 此前汇报给 Marty 的数字是 2180 条和 1059 条，那是更早时间点的统计。

字段（`cascade_risk` 和 `local_over_bin` 相同，由 `alerts.append_alerts` 写出）：

| 字段 | 类型 | 单位 | 含义 / null |
|---|---|---|---|
| `id` | str | — | `cascade_risk:<coin>:<side>:to_<dist>`，或 `local_over_bin:<coin>:<side>:k<k>`。同一 id 15 分钟内不重复写 |
| `ts` | int | ms | 写入时刻 |
| `coin` | str | — | 例如 `BTC`、`xyz:SP500` |
| `kind` | str | — | `cascade_risk` 或 `local_over_bin` |
| `px_now` | float | 价格 | HL mid |
| `levels` | list[float] | 价格 | `cascade_risk`：触发路径上每个档外沿对应的价格。`local_over_bin`：`[档中点价, 档外沿价]` |
| `as_of` | int | ms | 分析时刻（cascade 的 `generated_ts`）。Whale 会跳过超过 10 分钟的行 |
| `source` | str | — | `quant-bot/fusion/cascade` |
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

`price_move` 行的约定（**代码里有，但还没有任何行写出**），由 `price_move.to_alert()` 生成：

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
| `as_of` | int ms | 默认等于 `ts` |
| `source` | str | `quant-bot/fusion/price_move` |
| `sample_n` | int | 近 24h 实际存在的 bar 数 |
| `coverage` | dict | `available`、`bars_present_frac`、`bar_min`、`sync_n`、`via_sync` |
| `summary` | str | 中文摘要 |

`price_move` 行**没有 `side` 字段**。

### 3.3 `/workspace/quant-bot/fusion/data/binance_hist/`（fetch_binance_hist，一次性下载）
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
- 更新：**T+1**，不能实时。要补新日期，重跑 `python3 fetch_binance_hist.py --days N` 即可，已经存在的文件怎么处理以代码为准，未核实。

### 3.4 `/workspace/shared/coinalyze/`（coinalyze_collector，币安永续 OI、资金费率、清算、多空比的**唯一来源**）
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

**当前状态**：PID `1663911` 正在运行。截至 10:12:26 共 4 个周期，全部 `ok=True`，`calls_60s` 在 20–24 之间，429 为 0。

---

## 4. 校准摘要（`fusion/PRICE_MOVE_CALIBRATION.md`）
- **方法**：
  - 窗口 5、15、30 分钟。z = ln(P_t / P_{t-w}) ÷ (σ1m × √w)，σ1m 取**窗口起点之前** 24h 的 1 分钟收益标准差。
  - 每个窗口还要求超过一个最小绝对幅度：floor = k × σ_ref × √w。
  - 告警分 strong 和 watch 两档，另有多币同步路径。
  - 同一币同一方向冷却 30 分钟，冷却期内同向继续扩大可以发一次 escalation。
  - crypto 的推送 5 分钟内合并成一条。
  - 每滚动 60 分钟最多 2 条推送，算在总上限 6 条/小时之内。
- **数据**：
  - OKX 1m 30 天（09-27 到 10-27），覆盖 BTC、ETH、HYPE、ZEC、GOLD（XAU）。
  - HL 1m 约 2.5 天，HL 5m 约 16 天。
  - SP500、XYZ100、CL 没有 30 天的 1m 历史，阈值沿用 GOLD 的。
- **§3 旧基线**（即代码里现在的 `chosen_*` 参数）：crypto 合并推送 6.0 条/天，GOLD 2.1 条/天。
- **§11 保守档 A + G1**：Marty 先说过“大行情才推”。crypto 2.57 条/天，GOLD 1.07 条/天，合计 3.63 条/天。代价是 10-27 那波 BTC/ETH 行情抓不到，**没冻结**。
- **§12 按 10-27 那波短线反推**：Marty 后来说“把频率设成刚才那一波能捕捉到的阈值”。
  - **A′（推荐）**：只保留 15m 同步路径（≥2 币同向，z_sync 3.0，floor 2.0），关闭单币路径；GOLD 用 z 6.0、只看 5m、floor 3.5。合计 **4.76 条/天**，封顶丢 13.3%。10-27 那波能在 GOLD 18:46、BTC+ETH 18:47 抓到。GOLD 余量只有 0.28σ，比较脆弱。
  - **A**：单币 z 6.0 加 15m 同步（z 3.0，sync floor 2.5）；GOLD 用 z 5.5、只看 5m、floor 3.0。合计 **5.80 条/天**，封顶丢 14.9%。
  - **B（早抓 18:40）**：同步路径要求 ≥3 币、5m 窗口、z 2.0；GOLD 用 z 2.5。合计 **21.39 条/天**，封顶丢 36.3%，基本违背“省额度”。
  - **风险**：阈值是从单一事件反推的，BTC/ETH 余量只有 0.23–0.27σ，过拟合风险高，下次类似行情很可能漏掉。不能据此说有预测能力或收益优势。

---

## 5. 已知坑和数据缺口
1. **10-28 08:59–09:30 数据缺口**：机器卡住导致的，**不是**限流（Whale Bot 核对过累计计数后也同意）。这段时间所有采集都没有数据，回测时要剔除。
2. **event_study 跳过**：Whale 的 `hl_xyz_collector` 覆盖率循环停掉、`health.json` 过期时，event_study 会 `skipped=true`，不用旧数据。上次是 Whale 在 10-28 09:28 重启后恢复的。以后看到 `skipped` 就先查 Whale 那边。
3. **1m `to_alert` 时间戳多算 1 分钟的 bug（已修）**：`run()` 和 `to_alert` 各自加了一次 bar 长度。现在 `ts` 就是 bar 收盘时间，校准文档里的时间已经回改。
4. **Binance 现货 BTC/ETH 盘口覆盖不到 ±5%**：10-29 实测 BTC 只有约 −0.9%/+1.25%，ETH 约 ±4%，超出部分的档为 `null`。ZEC 和 HYPE 能完整覆盖。OKX 也有同样问题：BTC 约 ±0.85%，ETH 约 ±2.2%。
5. **Binance 历史归档晚 1 天（T+1）**：10-28 的日数据还没发布；资金费率只有月度归档，10 月份的还没有。
6. **SP500、XYZ100、CL 只有 HL 一个数据源**：没有 OKX 或 Binance 交叉核对（`venues.COINS` 里对应位置是 None）。GOLD 有 OKX XAU 对照，但两边有基差。
7. **`.venv` 缺 numpy**：`test_price_move.py` 跑不了。另外 `price_move` 的实盘 runner 以后如果用 `.venv` 跑，也会因为缺 numpy 失败。
8. **HL 限流是共用的**：Whale 和本项目用同一个 IP 的 Hyperliquid 额度。10-29 09:44 和 09:45 出现过 `http_429`，09:26 和 09:42 出现过超时。
9. **日志不轮转**：`run/cascade.log` 一直在涨，`event_study.log` 是空的，出问题时看不到线索。
10. **Coinalyze 清算数据是稀疏的**：缺 bar 不等于清算额为 0 的观测值。`liquidations_closed_window` 在进程刚启动、覆盖还不完整时为 null。

---

## 6. 等 Marty 拍板的事项（都**还没做**）
1. **价格异动阈值选 A′、A 还是 B**：推荐 A′，约 4.8 条/天；A 约 5.8 条/天；B 约 21 条/天。定下来之后要做三件事：
   - 把参数写进 `chosen_crypto_params` 和 `chosen_xyz_params`。
   - 新建实盘 runner：读 `shared/depth` 的 HL 20s mid，按分钟重采样后调用 `run()` 和 `to_alert()`，再追加写 `alerts.jsonl`。
   - Whale 打开真实推送。
2. **告警降噪**：当前 24h 有 2818 条（早先汇报的是 2180 条），其中 SP500 `local_over_bin` 占 1289 条（早先汇报 1059 条）。方案是做聚合和降频，还没实现。
3. **降低 HL 请求量**：
   - 现在每 20s 对 8 个 coin 各发 4 次 l2Book（nSigFigs 5、4、3、2），每分钟约 96 次。
   - 提议：BTC、ETH 保持原样；HYPE、ZEC 和 4 个 xyz 改为只用 3 个 nSigFigs 档、每 30s 一次。这样每分钟约 24 + 36 = 60 次，**少约 40%**（按请求次数算；按 HL 权重算的效果未核实）。
   - 代码还没改，`HL_NS` 仍是 `(5,4,3,2)`。
4. **删除 `/workspace/quant-bot/original/.pytest_quant_test/`**（624K，A 股测试遗留的数据库）：Stock Bot 说可以删，但还没得到 Marty 同意，所以没删。
5. **密钥轮换**：`original/` 里有真实密钥（见 §8），要不要轮换由 Marty 决定。

---

## 7. 长期偏好和规则
- 回复一律用**简体中文**。
- 监控名单**最多 8 个**，不要贪多。
  - crypto 顺序：BTC、ETH、HYPE、ZEC。
  - xyz 关键价位**永远**按 SP500、XYZ100（纳指）、GOLD、CL（原油）排序。
  - 下次重启时，币列表统一改成 `BTC,ETH,HYPE,ZEC,xyz:SP500,xyz:XYZ100,xyz:GOLD,xyz:CL`。cascade 已经改了；depth 和 event_study 还没改。
- **只做分析，不下单，不编造数据**。缺失的值就写 null，并说明原因。
- **所有 TG 推送都归 Whale Bot**，上限 6 条/小时。本项目只写 `alerts.jsonl`。
- **Binance 只用官方公开端点**（`data-api.binance.vision` 现货、`data.binance.vision` 归档）。fapi、api、dapi 从本机和两台美国 VPS（包括走 WARP）访问都返回 451。币安条款还会看用户本人所在地区，所以换非美国 VPS 绕过也不合规，**不要走这条路**。币安合约的实时数据走 Coinalyze。
- **永远不要读写 `/workspace/stock-bot/`**，那是 Stock Bot 的目录。
- 不发、不保留压缩包，上传或返回的压缩包用完就删。

---

## 8. 凭据（只写位置，不写值）
- **Coinalyze API key**：
  - `/workspace/shared/secrets/coinalyze.env`（权限 600，目录 700）
  - 副本在 `/workspace/quant-bot/secrets/coinalyze.env`，**采集器读的是这一份**
- **Coinalyze 账号**：用户名 `[REDACTED_USERNAME]`，注册邮箱 `[REDACTED_EMAIL]`。登录信息存在 Marty 的保险库条目「Coinalyze」里。
- **注意**：`req.marty` 这个收件箱属于 Quant Bot，Whale Bot 读不了。将来要找回密码或接收验证邮件，需要 Marty 出面处理。
- `/workspace/quant-bot/original/` 里有用户原始项目的**真实密钥**（`README.txt` 里写着“含真实密钥，勿外传”）。本文不列出具体文件和值。

---

## 9. 其他目录
- `/workspace/quant-bot/original/`（4.3M）：用户原始压缩包解压出来的币安订单流盯盘辅助项目，Windows + Python，**不下单**。
  - 子目录有 `engine/`、`analysis/`、`bridge/`、`dashboard/`、`data/`，以及 `AGENT_HANDOFF.md`（约 190KB，是该项目的权威档案）、`README.md`、`GPT审计.md`。
  - 还有 `.git` 和 `.pytest_quant_test/`（见 §6.4）。
  - 里面有真实密钥，不要外传。
- `/workspace/quant-bot/improved/`（3.8M）：在 original 基础上做了加固的版本，目录结构相同，另外多了 `调研与修改报告.md`。
  - `analysis/` 里有 `stat_validation.py`，`event_study.py` 引用了它。
  - 研究闸门结论是 `NO_POSITIVE_EDGE_CONFIRMED`，也就是**没有确认过正收益优势**。
- `/workspace/quant-bot/.venv/`：pytest 9.1.1，**没有 numpy**。
- `/workspace/quant-bot/README.txt`：说明目录归属。
- `/workspace/shared/FUSION_PLAN.md`：10-27 写的融合方案，可作为历史背景参考。
- `fusion/data/`：OKX 和 HL 的 1m/5m K 线 CSV（10-27 下载，供校准用），以及 `calibration_results.json`、`crosscheck_results.json`、`binance_hist/`。
