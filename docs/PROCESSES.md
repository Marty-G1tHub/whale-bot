> **冻结提示**：项目自 2026-11-05 13:33（Asia/Shanghai，UTC+8）起已整仓冻结，本文仅为 2026-10-29/30 的历史进程快照。现状与时间线见 [`docs/STATUS.md`](STATUS.md)。**切勿直接按本文启动任何采集、研究、watchdog、看板或 TG 推送进程。**

# PROCESSES.md — 当前常驻进程（只读快照）

快照：2026-10-29 约 10:00 Asia/Shanghai（UTC+8），来源 `ps -eo pid,lstart,args` + 每个进程的 cwd。本文件**仅记录**，没有停止、重启或修改任何进程。

**更新 2026-10-29 10:24（UTC+8）**：4 个 Quant 进程已从 `/workspace/quant-bot/fusion` 逐个切换到 `/workspace/whale-bot/quant`（新 venv `/workspace/whale-bot/.venv`，Python 3.13.5），输出路径不变（`/workspace/shared/{depth,fusion,coinalyze}`）。Quant 行为切换后的 `ps` 实测；hl-probe 行仍是 10:00 快照，未改动。启停一律用 `/workspace/whale-bot/quant/ctl.sh`，见 `OPS.md`。没有自动拉起（无 supervisor/cron）。
旧 pid（已停）：event_study 2886310（10:20:09 停）、cascade 1660978（10:20:41 停；10:00 快照记的是 2886309，与 HANDOFF 的 1660978 不一致，切换时 pidfile 与 ps 核对确认在跑的是 1660978）、coinalyze 1663911（10:21:13 停）、depth 1649063（10:23:04 停）。
⚠ 启动时间注意：较早进程的 lstart 可能因为机器挂起/时钟偏移而不准；近期进程（如 collector 09:29）与日志一致。
日志时间戳为本机时间（Asia/Shanghai，日志里不带时区标记）。

| pid | owner | cwd | 脚本 / 命令 | 日志 | 启动（Asia/Shanghai） | 打 HL? |
|---|---|---|---|---|---|---|
| 1628812 | Whale | /workspace/whale-bot/hl-probe | collector.py（xyz 持仓轮询 + trades/explorerTxs WS） | collector.log | 10-29 09:29 | 是 |
| 2884068 | Whale | /workspace/whale-bot/hl-probe | hlmain.py（主市场持仓 WS post + 强平确认） | hlmain.log | 10-28 23:58 | 是 |
| 1058057 | Whale | /workspace/whale-bot/hl-probe | main_collector.py（前 1000 排行榜，与 hlmain 重复） | main_collector.log | 10-28 21:13 | 是 |
| 1066619 | Whale | /workspace/whale-bot/hl-probe | opt_collector.py（期权） | opt_collector.log | 10-28 21:14 | 否 |
| 1200230 | Whale（合并后待定） | /workspace/whale-bot/hl-probe | cexcol.py（OKX/Gate/Bitget/MEXC/Deribit/dYdX） | cexcol.log | 10-28 21:40 | 否 |
| 2885820 | Whale | /workspace/whale-bot/hl-probe | wsnap.py | wsnap.log | 10-28 23:59 | 否 |
| 2886663 | Whale | /workspace/whale-bot/hl-probe | wflow.py | wflow.log | 10-29 00:00 | 否 |
| 1383547 | Whale | /workspace/whale-bot/hl-probe | wevents.py | wevents.log | 10-28 21:51 | 否 |
| 1709821 | Whale | /workspace/whale-bot/hl-probe | alerts.py（TG 推送） | alerts.log | 10-29 11:07 | 否 |
| 1709823 | Whale | /workspace/whale-bot/hl-probe | fusion_alerts.py --live（转推 Quant 候选） | fusion_alerts.log | 10-29 11:07 | 否 |
| 1119086 / 1119088 | Whale | /workspace/whale-bot/hl-probe | run_app.sh → uvicorn app:app 127.0.0.1:8765（看板） | app.log | 10-28 21:22 | 否 |
| 1381311 | Whale | /workspace/whale-bot/hl-probe | uvicorn wapi:app 0.0.0.0:8766（共享 API） | wapi.log | 10-28 21:47 | 否 |
| 1672925 | Whale（原 Quant） | /workspace/whale-bot/quant | `.venv/bin/python depth_collector.py --interval 20 --coins BTC,ETH,HYPE,ZEC,xyz:SP500,xyz:XYZ100,xyz:GOLD,xyz:CL --venues hyperliquid,okx,binance_spot --pidfile run/depth.pid` | run/depth.log | 10-29 10:23:04 | 是（l2Book） |
| 1671309 | Whale（原 Quant） | /workspace/whale-bot/quant | `.venv/bin/python cascade.py --loop 60 --coins BTC,ETH,HYPE,ZEC,xyz:SP500,xyz:XYZ100,xyz:GOLD,xyz:CL --pidfile run/cascade.pid`（import alerts.py 写 shared/fusion/alerts.jsonl；去重状态 run/alerts_state.json） | run/cascade.log | 10-29 10:20:41 | 否 |
| 1670962 | Whale（原 Quant） | /workspace/whale-bot/quant | `.venv/bin/python event_study.py --loop 60 --coins BTC,ETH,HYPE,ZEC,xyz:SP500,xyz:XYZ100,xyz:GOLD,xyz:CL --pidfile run/event_study.pid` | run/event_study.log | 10-29 10:20:09 | 否 |
| 1672059 | Whale（原 Quant） | /workspace/whale-bot/quant | `.venv/bin/python coinalyze_collector.py --loop 60 --pidfile run/coinalyze.pid`（Coinalyze key：/workspace/shared/secrets/coinalyze.env） | run/coinalyze.log | 10-29 10:21:40 | 否（打 Coinalyze，≤28 次/分） |

**更新 2026-10-29 10:46（UTC+8）**：
- cascade 于 10:35:18 重启（alerts.py 去重修复），新 pid 1686750。
- 新增常驻 price_move：pid 1695683，`.venv/bin/python price_move_live.py --loop 20 --pidfile run/price_move.pid`，日志 run/price_move.log，10:45:17 启动（首次 10:40:50）。打 HL：candleSnapshot 只在 24h 覆盖 <95% 时请求，每币最多 1 次/小时；有 run/price_move_candles.json 缓存时重启不请求。
- fusion_alerts.py --live 于 10:43:27 重启（合并组补丁），新 pid 1694611；10:44 起 `price_live=true`。
- 10-29 11:07 TG 推送 bot 换成 @martyswhalebot（Whale Bot），见 /workspace/whale-bot/tg-push/README.md。alerts.py 重启后新 pid 1709821，fusion_alerts.py --live 重启后新 pid 1709823，`price_live` 仍为 true。

非常驻（有代码，位于 /workspace/whale-bot/quant）：`price_move.py`（库，被 price_move_live.py import）；Quant `alerts.py` 不是独立进程（作为模块被 cascade.py import）；`fetch_candles.py`、`fetch_binance_hist.py` 为手动脚本。
不在本项目范围：stock-bot 相关进程（pid 1649635–1649640）。

**更新 2026-10-29 11:18（UTC+8）— HL 429 修复 + 机器重启后恢复**：
- 11:15 左右 box 被宿主重启（`uptime` 11:17 时 up 2 min），**所有进程丢失**，且 `/workspace/whale-bot/hl-probe/.venv`、`/workspace/whale-bot/.venv` 不存在了。11:17 用 `uv venv` 重建：hl-unified 按 `requirements.lock.txt`；hl-probe 装 fastapi、uvicorn、requests、websockets、pillow、numpy（playwright 只给 shoot*.py 截图脚本用，没装）。pytest 79 passed。
- `main_collector.py` **已停用**（10:57），start_all.sh 里已注释。它和 hlmain 重复；`optx.py` 改读 whale.db `m_pos_now`。
- 11:17–11:18 重新拉起（新 pid）：collector 5676、hlmain 5677、wevents 5678、wsnap 5679、wflow 5680、opt_collector 5681、cexcol 5682、app :8765 5683、wapi :8766 5684；depth 5697、coinalyze 5753、event_study 5796（用 ctl.sh 启动）。
- **重启后没拉起**（属于另一 executor 或推送侧，留给 owner 决定）：cascade、price_move_live、fusion_alerts.py --live、alerts.py（TG）。
- 所有打 HL 的进程都走共享限速器 `/workspace/whale-bot/lib/hlrate.py`，见 OPS.md §9。

## 10-29 11:32–11:40 更新（重启后恢复 + 看门狗）
- cascade 主市场持仓兜底改读 whale.db `m_pos_now`（3h 内），xyz 仍读 hl.db `pos_now`；quant 测试 80 passed。
- price_move_live 的 candleSnapshot 请求走 hlrate（proc=price_move, weight 20, max_wait 60s）。
- 11:32 起：cascade、price_move（state restored）、alerts.py、fusion_alerts.py --live（mode=live, price_mode=live）。
- 11:34 起：看门狗 `whale-bot/tools/watchdog.sh`，日志 `hl-unified/run/watchdog.log`；开机恢复 `hl-unified/tools/boot.sh`（见 OPS.md §9.4）。
- SOL depth latest 文件移到 `_retired/`；hlmain 状态行去掉 SOL（11:37 重启 hlmain）。

## 10-29 17:38 更新（r3：挂起恢复修复）
- 重启：hlmain 59769、collector 59770、alerts.py 59771（17:38:25）。原因与改动见 OPS.md §9.5。

## 10-30 01:25 更新（只记录研究管线 v1 + 推送全停）
- 推送全停：`/workspace/whale-bot/tg-push/PAUSED` 存在；hl-probe `alerts_config.json push.enabled=false`、`fusion_alerts_config.json live=false`（热加载）→ alerts.py / fusion_alerts.py 继续跑但只写 DRY 日志；push_photo_tg.py 首个检查 PAUSED → SKIP。
- 新增 4 个常驻（目录 /workspace/whale-bot/research，`ctl.sh` 控制，看门狗已登记）：volcard=683415 delever=683440 gamma=683473 markout=683503 
  | 名称 | 命令 | 日志 | 输出 | 打 HL |
  |---|---|---|---|---|
  | volcard | `.venv/bin/python rs_volcard.py` | research/run/volcard.log | data/volcard.jsonl, data/bars_1m/ | 否（只读 DB） |
  | delever | `.venv/bin/python rs_delever.py` | research/run/delever.log | data/delever_state.jsonl, delever_events.jsonl | 否 |
  | gamma | `.venv/bin/python rs_gamma.py` | research/run/gamma.log | data/gamma.jsonl | 否 |
  | markout | `.venv/bin/python rs_markout.py` | research/run/markout.log | data/markout/YYYYMMDD.jsonl | 是：1 条 WS（trades×4），hlrate proc=rs_markout 上限 20/min |
- 预注册：/workspace/whale-bot/research_advanced/preregistration.md（sha256 见 preregistration.sha256）；评估 `research/eval.py`。
