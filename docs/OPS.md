# OPS.md — Quant 常驻进程运维（owner: Whale，2026-10-29 起）

代码目录：`/workspace/whale-bot/quant/`（原 `/workspace/quant-bot/fusion`，10-29 迁入）。
解释器：`/workspace/whale-bot/.venv/bin/python`（Python 3.13.5；pytest 9.2.0、numpy 2.5.4、pandas 3.0.6；完整锁定见 `/workspace/whale-bot/requirements.lock.txt`）。
时间：日志与本文均为本机时间 Asia/Shanghai（UTC+8）；数据文件内时间戳为 UTC ms（Coinalyze `t` 为 UTC 秒），见 SCHEMA §2。

## 1. 五个常驻进程
| 名称 | 脚本与参数 | 输出 | 状态文件 | 外部额度 |
|---|---|---|---|---|
| depth | `depth_collector.py --interval 20 --coins <COINS> --venues hyperliquid,okx,binance_spot --pidfile run/depth.pid` | /workspace/shared/depth/ | （无；归档自带 200MB/7 天轮转） | 与 hl-probe 共用 HL IP 限流 |
| cascade | `cascade.py --loop 60 --coins <COINS> --pidfile run/cascade.pid` | /workspace/shared/fusion/<coin>_latest.json\|md、alerts.jsonl | `run/alerts_state.json`（alerts 去重） | 无 |
| event_study | `event_study.py --loop 60 --coins <COINS> --pidfile run/event_study.pid` | /workspace/shared/fusion/<coin>_event_study.json\|md | 无 | 无 |
| coinalyze | `coinalyze_collector.py --loop 60 --pidfile run/coinalyze.pid` | /workspace/shared/coinalyze/ | 无（按 jsonl 最后一个 `t` 去重；启动回填 6h） | Coinalyze key 40 次/分，采集器自限 28 |
| price_move | `price_move_live.py --loop 20 --pidfile run/price_move.pid` | /workspace/shared/fusion/alerts.jsonl（kind=price_move，flock 追加） | `run/price_move_state.json`（Dedup/合并链/已写 id；last_bar 超过 60 分钟或 profile 不符则作废）、`run/price_move_status.json`（各币 mid 年龄、覆盖、σ、z、armed）、`run/price_move_candles.json`（candle 缓存） | HL candleSnapshot：仅在 24h 覆盖 <95% 时补，每币最多 1 次/小时，币间隔 3s，429 退避 5/10/20/40s |

`<COINS>` = `BTC,ETH,HYPE,ZEC,xyz:SP500,xyz:XYZ100,xyz:GOLD,xyz:CL`。
Coinalyze 密钥：`/workspace/shared/secrets/coinalyze.env`（一行 `COINALYZE_API_KEY=`，600）。**不要打印、cat 或写进日志。**
当前 pid 见 `PROCESSES.md`，或运行 `./ctl.sh status all`。

## 2. 启停：只用 `ctl.sh`
```
cd /workspace/whale-bot/quant
./ctl.sh status all
./ctl.sh stop cascade
./ctl.sh start cascade
./ctl.sh restart depth
```
- `start`：若同名脚本在**任何目录**已在运行（含旧 /workspace/quant-bot），拒绝启动——绝不能同时跑两个 depth（HL 限流）或两个 coinalyze（同一 key）。启动方式为 `setsid nohup`，清除所有 `FUSION_*` 环境变量，stdout/stderr 追加到 `run/<name>.log`，2 秒后核对 pidfile。
- `stop`：只在 pidfile 的 pid 的 cmdline 含该脚本且 cwd 为本目录时才 `kill`（SIGTERM），最多等 30 秒，**不会强杀**。超时会提示，需人工判断。depth 停止可能要 ~30 秒（正在进行的一轮抓取）。
- `restart coinalyze` 会在停止后等 65 秒再启动，避免旧进程最后一轮调用与新进程回填叠加超过 40 次/分。
- **没有自动拉起**：无 supervisor、无 cron、无 systemd。进程挂了需人工 `./ctl.sh start <name>`。
- 停 cascade 不丢去重状态（`run/alerts_state.json` 原子写）；停 coinalyze 后重启会从 jsonl 最后的 `t` 续写（启动回填 6h，按 `t` 去重），snapshot.jsonl 会缺停机期间的行。

## 3. 日志封顶（logcap）
- `logcap.py` 的 `rotate_own_stdout(max_bytes=20MB)` 在五个进程每轮循环开头调用一次：若自身 stdout 指向的日志 ≥20MB，复制为 `run/<name>.log.1`（覆盖旧的），再原地截断原文件。O_APPEND 写入不需重开 fd。
- 每个日志最多约 40MB。复制与截断之间写入的个别行可能丢失（可接受）。
- 不涉及任何守护进程或 cron。`/workspace/shared/depth/archive/` 的轮转是 depth_collector 自带的（按 UTC 日或 200MB，保留 7 天），与 logcap 无关。
- `alerts.jsonl` 本身**没有**轮转（实测 10:08 为 8325 行，10:26 为 8700 行、约 11.7MB；近期写入频率明显高于 HANDOFF 记录的 2818 行/24h）；是否轮转需 Whale 与消费者（fusion_alerts.py）一起决定，未做。

## 4. 测试
```
cd /workspace/whale-bot/quant && /workspace/whale-bot/.venv/bin/python -m pytest -q tests
```
10-29 结果：63 passed（alerts 6、cascade 6、coinalyze 6、depthbins 16、event_study 4、price_move 16、whale_io 6、logcap 3）。10-29 10:45 更新：72 passed（alerts +3 去重；price_move 改为 A 冻结断言并加 10-27 事件与 step==run；新增 test_price_move_live 4）。`price_move` 依赖 pandas（`window_stats` 内部懒加载）。

## 5. 健康检查
```
/workspace/whale-bot/.venv/bin/python /workspace/whale-bot/quant/tools/health_snapshot.py
```
只读，输出（UTC+8）：depth status 的 pid/更新时间/不健康组合，BTC 与 GOLD 各 venue mid，Coinalyze pid/cycles/calls_60s/429，各币 `<coin>_latest.json` 与 `_event_study.json` 的 generated_ts、binance_perp，alerts.jsonl 大小/mtime。
正常基线（10-29）：
- depth 不健康组合固定 7 个（xyz 在 binance_spot 无对应、SP500/XYZ100/CL 在 OKX 无对应），其余 17 个 healthy。
- Coinalyze：calls_last_60s 20–24，http_429_total 0。
- 各 generated_ts 落后不超过 ~90s；xyz 品种 binance_perp 为 None 属正常。
- event_study：10-29 前 ZEC、SP500、XYZ100、CL 的 n_events_raw=0（wevents 未覆盖）；10-29 起 wevents 已覆盖这 4 个币，事件数需要时间累积。
日志：`tail run/*.log`。depth 偶发 `http_429` / `net_error:TimeoutError` WARNING 会自行退避重试。

## 6. 手动脚本（非常驻）
- `fetch_binance_hist.py --days N`：补 data.binance.vision 归档到 `quant/data/binance_hist/`（T+1）。
- `fetch_candles.py`、`run_calibration.py`、`calib_*.py`、`price_move_backtest.py`、`run_crosscheck.py`、`imbalance_check.py`：研究/校准用。
- `price_move.py`：检测库；常驻 runner 是 `price_move_live.py`（见 §1、§8）。`backtest_frozen.py` 打印冻结参数 A 的回测。

## 8. price_move_live 要点（10-29 起）
- 数据：depth 写的 `/workspace/shared/depth/<coin>.jsonl`（+archive）中 HL 行（ok、非 stale、mid>0），每分钟取最后一个 mid 作为 1m 收盘；缺的分钟用 HL candleSnapshot 1m close 补（只用于 σ 和窗口起点）。
- **触发 bar 必须是实时 mid**；是 candle 或缺失 → 不发（计入 status `dropped_non_mid_bar`）。σ 为 NaN（历史不够）→ 不发。
- 只在 bar 收盘后 8s 处理；只发 3 分钟内的 bar；全新启动（无有效 state）先静默回放 60 根预热，不发。
- 去重/冷却/升级、crypto 同步路径、5 分钟合并链与回测同一套代码（`price_move.step`/`Dedup`）。
- `--dry`：只打印，不写 alerts.jsonl、state、status。
- 推送侧：fusion_alerts.py 需 `price_live=true`（fusion_alerts_config.json，热加载）且 `--live`；price 配额 2/h（`quota_borrow=true` 时可借用其它类别空余），总上限 6/h。

## 7. 保持不变的标识符
`alerts.py` 的 `SOURCE="quant-bot/fusion/cascade"`、`price_move.py` / `price_move_live.py` 的 `source="quant-bot/fusion/price_move"`、HTTP User-Agent `quant-bot-fusion*` 是数据/客户端标识，不是路径，迁移时故意没改（消费者可能按 source 匹配）。

### 8.x xyz 重开保护（2026-10-29）
18:00 ET（周日–周四）后 2 小时内的 xyz price_move 只写不推（push_suppressed=reopen_guard）。EDT=06:00–08:00 CST，EST（11-01 起）=07:00–09:00 CST。查看：`grep reopen_guard /workspace/shared/fusion/alerts.jsonl`；fusion 决策日志 reason=push_suppressed:reopen_guard。规则详见 quant/PRICE_MOVE_CALIBRATION.md §14。

## 9. HL 共享限速器（10-29 起）
- 代码：`/workspace/whale-bot/lib/hlrate.py`。用 fcntl 锁 `run/hlrate.lock` 做跨进程记账，状态文件是 `run/hlrate_state.json`：保留 60s 事件，外加 240 分钟的逐分钟统计（weight、calls、429、wait_s）。
- 配置：`/workspace/whale-bot/run/hlrate_config.json`，每 10s 热加载。
  - `budget`：rest 900、ws 900 weight/min。官方 REST 上限是每 IP 1200/min。
  - `proc_caps`：collector 680、depth 220。
  - `burst_10s_factor`：1.5，即 10s 内最多用 budget/6×1.5。
  - `bulk_reserve`：60。持仓轮询（bulk=True）要在预算和进程上限里各让出 60，留给 ctx、meta、强平确认，不然 2-weight 的轮询会把 20-weight 请求饿死。10-29 11:06 就出过这个事：collector 的 trades WS 重连时拿不到 meta 配额，卡死了 5 分钟。
  - `cooldown_base_s`：5，`cooldown_max_s`：60。任何进程遇到 429 都触发**全局**冷却，时长 5·2^streak 秒（上限 60s）；120s 内没有新 429，streak 归零。
- 权重按官方文档。weight 2 的有：l2Book、allMids、clearinghouseState、orderStatus、spotClearinghouseState、exchangeStatus。userRole 是 60，其余都是 20。userFills*、recentTrades 等每返回 20 条加 1，candleSnapshot 每 60 条加 1（用 `add_extra` 事后记账）。
- 接入情况：
  - hl-probe `collector.py`：REST，bulk 轮询加 ctx/meta。
  - `hlmain.py`：WS post，记在 `ws` 通道。
  - quant `venues.fetch_hl`：l2Book，最多等 15s，超时抛 `FetchError("hl_rate_limiter_wait")`。
  - `price_move_live` 的 candleSnapshot **没有接入**（不在本次范围），只靠它自己的退避。
- ⚠ 文档没写 WS post 和 REST 是不是共用同一个 1200/min。这里把 ws 单独算 900，是假设，没验证过。实测 ws 900 + rest ~790 的情况下，15 分钟内两个通道都是 0 次 429（见下）。
- 健康检查（只读）：`/workspace/whale-bot/.venv/bin/python /workspace/whale-bot/tools/hl_rate_report.py --since "MM-DD HH:MM" [--until ...]`。它输出这些内容：
  - 各进程日志里的 429 次数。
  - hlmain polls/min。
  - 限速器各 proc 每分钟 weight。
  - 8 个币的持仓文件年龄，以及 5m、15m 内刷新过的名义价值占比。
  - coverage.json 各币年龄。
  - events.jsonl 按币和 kind 计数。
  - depth、coinalyze 文件年龄。
- 实时状态：`python -c "import sys;sys.path.insert(0,'/workspace/whale-bot/lib');import hlrate;print(hlrate.status())"`

### 9.1 监控币种（10-29 起）
- 8 个：BTC、ETH、HYPE、ZEC、xyz:GOLD、xyz:SP500、xyz:XYZ100、xyz:CL。SOL、XRP、DOGE、SUI、BNB 已移除。
- 期权（opt_collector）只保留 BTC、ETH、HYPE 和黄金（XAU/PAXG）。
- 不再写的旧持仓文件已移到 `/workspace/shared/whale/positions/_retired/`。旧的 `/workspace/shared/depth/latest/SOL.json` 已移到 `/workspace/shared/depth/latest/_retired/`；hlmain 状态行也不再列 SOL。
- wevents 对 ZEC、SP500、XYZ100、CL 用的阈值是**配置值，没校准**。SP500、XYZ100、CL 没有 CEX 来源，所以没有 cex_* 事件。

### 9.2 持仓轮询调度（hlmain / collector）
- 原来按 `prio DESC, next_poll ASC` 取地址，饱和时就退化成轮转：主市场持仓中位年龄约 2100s，15 分钟内刷新过的名义价值只有 0.3–1.5%。
- 现在按迟到比取地址：`s = (now-last_poll)/max(next_poll-last_poll, 30s)`，上限 20。prio<3（非持仓、或只持有非监控币）的地址 ×0.5，每批取 20 个。饱和时所有地址的间隔按同一倍数拉长。
- 轮询间隔只按**监控币**的持仓价值算。只持有非监控币的地址：prio 2，间隔 3h。

### 9.3 重启 hl-probe 侧（无 supervisor）
```
cd /workspace/whale-bot/hl-probe
pkill -f "python collector.py"; pkill -f "python hlmain.py"      # 其它同理
setsid nohup .venv/bin/python collector.py >> collector.log 2>&1 < /dev/null &
setsid nohup .venv/bin/python hlmain.py   >> hlmain.log   2>&1 < /dev/null &
# 或 ./start_all.sh（幂等; 注意它也会拉起 alerts.py 和 fusion_alerts.py --live）
```
**box 重启后 venv 可能丢失**（10-29 11:15 发生过一次）。重建：`/workspace/whale-bot/tools/rebuild_venvs.sh`（只在 venv 缺失/导入失败时重建；`--force` 强制）。等价手工命令：
```
cd /workspace/whale-bot && uv venv --python /usr/bin/python3 .venv && uv pip install --python .venv/bin/python -r requirements.lock.txt
cd /workspace/whale-bot/hl-probe   && uv venv --python /usr/bin/python3 .venv && uv pip install --python .venv/bin/python fastapi uvicorn requests websockets pillow numpy
```
（playwright 只给 shoot*.py 截图用，没装。推送脚本 push_photo_tg.py 用系统 python3，不依赖 venv。）

### 9.4 开机恢复与看门狗（10-29 11:34 起）
- box 上 PID 1 是 tini，没有 cron/crontab，systemd 不可用，所以**没有真正的 @reboot**。box 重启后要有人（或任一 agent）跑一次：
  `/workspace/whale-bot/tools/boot.sh` —— 检查/重建 venv → `hl-probe/start_all.sh`（hl-probe 全部 + quant ctl.sh 五个）→ 拉起看门狗。幂等，可重复跑。
- `start_all.sh` 末尾已加 quant 段：对 depth/cascade/event_study/coinalyze/price_move 中不在运行的调 `ctl.sh start`。
- 看门狗 `tools/watchdog.sh`：每 60s 检查 11 个 hl-probe 进程 + 5 个 quant 进程，挂了按原命令行拉起，每次写一行到 `run/watchdog.log`。flock 单实例（`run/watchdog.lock`）。同一进程 1h 内最多拉 3 次，超了只记 SKIP。venv 缺失时不拉。停止：`pkill -f tools/watchdog.sh`。
- 重启不会刷屏：alerts.py 启动先跑基线轮（只登记冷却不推送）；fusion_alerts 从 state 的 offset 续读，>600s 的行按 stale 丢弃；cascade 的 15 分钟去重在 `quant/run/alerts_state.json`，重启后保留。


### 9.5 box 挂起恢复导致的数据过期（10-29 r3 修复）
- 根因：box 在没有 agent 活动时会被宿主**整机挂起**（不是重启：进程都在，`/proc/uptime` 不计挂起时间）。10-29 实测挂起段（所有日志同时断档）：11:57→13:31、13:41→14:14、14:19→15:27、15:49→16:00、16:05→17:04、17:26→17:35（CST）。挂起期间什么都不跑，恢复后：
  - hlmain 的 WS 是半开连接，要等 ping 超时 / 30s ctx 超时才重连；ctx_loop、maint_loop 按单调时钟"续睡"，覆盖率最多再晚 300s 才算。
  - alerts.py 恢复瞬间就跑一轮，看到的是挂起前的标记价/覆盖率 → 加密币被新鲜度闸门跳过（13:31、16:00 快报缺加密币；17:04–17:08 加减仓/逼近跳过）。
- 修复（备份 `*.bak-20261029-r3`）：
  - `hlmain.py`：新增 `resume_watch`（墙钟比单调时钟多走 >20s 即判定恢复）→ 主动关闭 post/trades WS 立即重连、唤醒 ctx_loop 立即刷新、ctx 成功后立刻算一次覆盖率；覆盖率间隔 300→120s（`COV_EVERY_S`）；限速器等待加上限（超时抛 `hl_rate_limiter_wait`，计 `rl_wait_timeout`），future 在拿到额度后才登记。状态行仍约 5 分钟一行。
  - `collector.py`：cov_loop 改为按墙钟 120s 到期，且要求 ctx 60s 内刷新过（xyz 覆盖率）。
  - `alerts.py`：主循环检测到墙钟跳 >60s 时先等 150s（`RESUME_GRACE_S`）再评估。阈值、推送规则、卡片内容都没改，过期闸门照旧。
- 仍存在：挂起期间没有采集也没有推送（数据缺口），这不是代码能修的；要彻底避免需让 box 保持活跃（由 owner 决定）。

### 9.5 补充 (18:00 CST)
- hlrate.py (备份 hlrate.py.bak-20261029-r3): bulk=True 时 10s 突发上限再让出 bulk_reserve/2, 防止 2 权重持仓轮询把 20 权重 ctx 饿死 (17:59 出现过 ctx limiter_wait 超时).
- hlmain: hl_rate_limiter_wait (本地限速器等待超时) 不再计入 rl (那不是 HL 429), 单独计 lim_to; 状态行加 resumes.
- 已知: 18:07 起 collector 每 ~60s 撞一次 HL 429 (全局冷却 streak 上升), 而本机 1 分钟用量很低; 出口是共享代理 (DNS <SHARED_PROXY_DNS_IP>), 可能是出口 IP 层面的限流, 不在代码里. 冷却期间 hlmain 持仓轮询降速, ctx/marks 仍 <300s.

## 10. 只记录研究管线 v1（10-30 起）
- 全部 log-only：不推送、不交易、不告警，不 import Telegram 代码；只读 DB（`mode=ro`），只追加写 `research/data/*.jsonl`；缺失 = null。
- 控制：`/workspace/whale-bot/research/ctl.sh start|stop|restart|status [volcard|delever|gamma|markout|all]`（重复启动会 REFUSE）。看门狗 `RESEARCH` 段每 60s 检查，挂了用 ctl.sh 拉起（同样 1h 内最多 3 次）；`tools/boot.sh` 开机时 `research/ctl.sh start all`。
- 限流：只有 rs_markout 联网（HL WS trades，每条 subscribe/ping 经 hlrate ws 通道，实际 ≈1.2/min）。`run/hlrate_config.json` proc_caps：collector 560 + depth 160 + rs_markout 20 ≤ 1000/min。
- 评估：`cd /workspace/whale-bot/research && ../.venv/bin/python eval.py [--exploratory]`；OOS1 = 10-31→12-01 UTC，OOS2 = 12-01→01-01 UTC；不足 200 事件（每期 ≥100）时输出"样本不足/无结论"。
- 改参数 = 违反预注册：必须写 v2 并用新样本外期。冻结校验：`cd /workspace && sha256sum -c research_advanced/preregistration.sha256`。
- 数据缺口：box 无 agent 活动时会被宿主挂起（见 §9.5），挂起期间所有记录为 null；事件积累速度取决于 box 在线率（10-23~10-30 实测约 27%）。
- 看门狗注意：`pkill -f tools/watchdog.sh` 后，孤儿 `sleep 60` 仍持有 `run/watchdog.lock`（fd 9 继承），新实例会报 already running；等 60s 或 kill 该 sleep 再启动。另外别在同一条 shell 命令里既 pkill 又启动（pkill -f 会匹配到这条命令本身）。
- 旧信号（alerts.py、fusion_alerts.py、cascade）不再视为告警：继续写 DRY 日志供研究，不推送。

### 10.x 人工暂停单个研究进程（10-30 01:40 增）
`touch research/run/HOLD_<name>` 后 `research/ctl.sh stop <name>`，watchdog 将跳过它；恢复：`rm research/run/HOLD_<name>; research/ctl.sh start <name>`。
归因测试 10-30 01:36–01:41 CST：停掉 rs_markout 后 collector(REST) 仍在 01:36/01:37 各吃 1 次 429（最后一次 01:37:43，weight 仅 ~38/min），说明 01:30 起的 429 与 rs_markout 无关，属出口 IP/共享代理层限流（见 9.5 补充）。
