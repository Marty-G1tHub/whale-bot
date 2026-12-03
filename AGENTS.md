# AGENTS.md — 给拉取本仓库的 Agent

本文面向任意通过 GitHub MCP 或 `git clone` 取得本仓库的 Agent。先读完再改文件或提建议。所有时间均为 Asia/Shanghai（UTC+8），除非另有标注。

**冷启动阅读路径（无记忆接手必须走完）：** [`AGENTS.md`](AGENTS.md)（本文件）→ [`docs/HANDOFF.md`](docs/HANDOFF.md)（完整交接与研究成果）→ [`docs/STATUS.md`](docs/STATUS.md)（时间线与现状）。不要只读本文件就启动服务或改业务代码。


## 1. 当前冻结状态

- 自 **2026-11-05 13:33（Asia/Shanghai）** 起，项目整仓冻结。证据文件：仓库根目录 `FROZEN`。
- Telegram 推送自 **2026-10-30 00:58** 起暂停。证据文件：`tg-push/PAUSED`（删除该文件才会恢复推送，必须先得到 Marty 明确同意）。
- **未经 Marty 明确批准，禁止启动任何采集、研究、watchdog、看板或 TG 推送进程**，包括但不限于 `tools/boot.sh`、`tools/watchdog.sh`、`hl-probe/start_all.sh`、`quant/ctl.sh`、`research/ctl.sh` 以及直接运行其中的 Python 脚本。
- 仅允许语法检查等只读核验（例如 `python -m py_compile`、`bash -n`）。不要为了“验证能不能跑”而启动服务。

## 2. 核心规则与红线

1. **唯一工作根目录**是 `/workspace/whale-bot/`（Git 仓库根）。禁止在 `/workspace` 根目录创建任何文件或目录（含 `.venv`、缓存、临时文件）。禁止写入其他 bot 的目录。
2. `/workspace/shared/` 是跨 bot 共享目录，未经 Marty 明确指定不要搬迁、改名或写入。本仓库不包含这份共享数据。
3. **不读取、不打印、不提交密钥或 Token**。包括 `tg-push/secrets/*`（尤其是 `telegram.json`）、`WHALE_TG_TOKEN`、Coinalyze 凭据（仓外路径 `/workspace/shared/secrets/coinalyze.env`）、任何 `.env` / `*secret*` / `*token*`。只需列出路径、权限和大小。
4. **不要修改**以下冻结/预注册证据：`FROZEN`、`tg-push/PAUSED`、`research_advanced/preregistration.md`、`research_advanced/preregistration.sha256`。也不要改 `.bak*` 或历史日志来“整理仓库”。
5. 私密目录权限应为 `700`、私密文件应为 `600`（`tg-push/secrets/` 目录 700，其内文件 600）。
6. **数据真实性优先**：没有的数据就写缺失/null，不补 0、不插值、不编造行情或结论。未核实的事项标明 TODO。
7. 不要顺手修改业务 Python 里尚未批准修复的旧绝对路径；若发现，记在本文或 issue 里等待授权。
8. 迁移或移动文件时使用不覆盖的 `mv`，保留隐藏文件、权限和 Git。归属不明的文件不要删除；删除必须有 Marty 的明确授权。

## 3. 目录与模块地图

### 真实业务目录（有代码）

| 目录 | 作用 |
|---|---|
| `hl-probe/` | Whale 主栈：大户持仓/清算采集、看板（`app.py` :8765、`wapi.py` :8766）、告警与融合告警、期权与 CEX 采集 |
| `quant/` | 原 Quant Bot（2026-10-29 迁入）：盘口深度、cascade、event_study、price_move、Coinalyze 采集、回测与校准 |
| `research/` | 只记录（log-only）研究管线：volcard / delever / gamma / markout，不推送、不交易 |
| `research_advanced/` | 预注册方案与研究报告（`preregistration.md` 及其 sha256 为冻结证据，勿改） |
| `tg-push/` | Telegram 唯一推送出口（`push_photo_tg.py` 发图；`push_card_tg.py` 已废弃） |
| `lib/` | 共享库。**路径入口是 `lib/paths.py`**（及 `lib/paths.sh`），由 `__file__` 推导仓库根；另有 `hlrate.py`、`dailyrange.py` |
| `tools/` | `boot.sh`、`watchdog.sh`、`rebuild_venvs.sh`、`hl_rate_report.py`（冻结期间不要执行启动类脚本） |
| `run/` | 限速配置 `hlrate_config.json`、运行锁与历史状态（状态文件默认不入库） |
| `audits/` | 一次性审计与诊断（告警价位距离、黄金清算档位等），含 stage 副本，不是常驻服务 |
| `docs/` | 文档。现状与时间线以 `docs/STATUS.md` 为准；`docs/PROCESSES.md` 只是 2026-10-29/30 历史快照 |
| `migration/` | 2026-11-07 由 `/workspace/hl-unified` 改名为 `/workspace/whale-bot` 的证据与 Phase-B 规划（Phase-B 暂停中） |

Quant 与 Whale 的分工：Quant 只写告警候选到共享 fusion 产物；Whale（`tg-push` + `hl-probe` 告警进程）是唯一 Telegram 出口。

### 仅有占位 README、代码尚未迁入的目录

`alerts/`、`analysis/`、`collect/`、`dashboard/`、`data/`、`tests/` —— 里面基本是指向上述真实目录的说明。根目录 `tests/README.md` 也是索引；Quant 单测实际在 `quant/tests/`，Whale 侧目前主要是 `hl-probe/tests/test_r4_reach.py`。

依赖锁定文件：`requirements.lock.txt`（pytest / numpy / pandas / websockets 等）。当前工作树里 **没有** `.venv`。

## 4. 监控标的与既定规则

固定 8 个标的，不要擅自增减：

- crypto：`BTC`、`ETH`、`HYPE`、`ZEC`
- xyz：`GOLD`、`SP500`、`XYZ100`、`CL`（代码里常写作 `xyz:GOLD` 等）

既定产品规则：

- xyz 开盘前 2 小时：只记录、不推送（开盘保护）。
- 告警价位必须是日内可达的，不报远离当前价、当日到不了的档位。
- Telegram 统一走 `@martyswhalebot`；推送通道是 `tg-push/push_photo_tg.py`（sendPhoto）。当前有 `PAUSED`，不会实推。

## 5. 仓外依赖（clone 之后默认没有）

本仓库按设计 **不包含**：

- Python 虚拟环境 `.venv/`（文档里的 `/workspace/whale-bot/.venv` 需在获准后自行创建）
- 历史数据库与数据文件（`hl-probe/data/*.db`、`research/data/*.jsonl`、`quant/data/` 等）
- `/workspace/shared/` 下的共享产物（`whale/`、`depth/`、`fusion/`、`coinalyze/`、`ranges/`）
- Coinalyze 密钥文件 `/workspace/shared/secrets/coinalyze.env`（采集器从这里读，从不把 key 写进日志或本仓库）
- `tg-push/secrets/telegram.json`（Bot token 与 chat_id）

因此：只读代码和文档可以立刻进行；要复现采集或推送，必须另有共享数据、密钥，且先得到 Marty 对解冻/启动的明确批准。

## 6. 已知技术债与待办（不要擅自开工）

业务 Python / 配置中仍残留旧绝对路径（改名时未获批准一并修改）。记录如下，**修复需单独授权，不要借文档或迁移顺手改代码**：

残留 `/workspace/hl-probe`：

- `hl-probe/cryptoview.py`、`hl-probe/db.py`、`hl-probe/wcommon.py`、`hl-probe/tests/test_r4_reach.py`、`hl-probe/probe_opt/db.v1.py`
- `quant/cascade.py`、`quant/event_study.py`、`quant/tests/test_reopen_guard.py`
- `research/common.py`
- 审计副本：`audits/alert_dist_audit/` 下若干脚本（`analyze.py`、`ocr.py`、`replay*.py`、`stage/` 等）

残留 `/workspace/tg-push`：

- `tg-push/push_card_tg.py`、`tg-push/push_photo_tg.py`
- `hl-probe/fusion_alerts.py`、`hl-probe/alerts_config.json`、`hl-probe/fusion_alerts_config.json`
- 审计副本：`audits/alert_dist_audit/stage/alerts.py`、`alerts.base.py`、`fusion_alerts.py`
- `research_advanced/preregistration.md` 中也有旧路径，但该文件是冻结证据，**禁止修改**

其他暂停/待办：

- Phase-B 内部 Python 重构（B3–B7）仍暂停，见 `migration/2026-11-07/phaseB/PLAN.md`，无新批准不要继续。
- 加密币 mark/coverage 过期故障，以及按修正方案改卡片/推送（需重放验证后再上线）——冻结前仍待完成，解冻前不要自行上线。
- `lib/paths.py` 已作为统一路径入口（实现按 `__file__` 计算根目录可用）；文件头注释仍可能写着旧名 “hl-unified”，那只是注释债务。
- 根 README 曾长期停留在「hl-unified 骨架草案」口径；以本文件和 `docs/STATUS.md` 为准。
- `alerts/`、`analysis/`、`collect/`、`dashboard/`、`data/`、`tests/` 的代码迁入尚未发生，只是目录规划。

## 7. GitHub MCP 读取与后续迭代规范

- **cursor-github MCP 可用于**：读仓库与文件（如 `get_repository`、`get_git_tree`、`get_file_contents`）、搜索代码、查看 commits，以及提 Issue / 开 PR（在已有分支的前提下）。
- **MCP 不能替代 git 写操作**：建仓、`git commit`、`git push` 需用 `gh` / `git` CLI。不要把密钥、数据文件或运行态写进提交。
- 修改通过分支提交，不要直接在不明状态下改 `main` 上的冻结证据。
- 每次提交前必须检查：暂存区没有 `secrets/`、`*.env`、数据库、日志、备份、图片与超大文件；对暂存文本再做脱敏扫描（Telegram token、API key、chat_id、个人邮箱、不必要的公网 IP）。
- 本地迭代同样只在 `/workspace/whale-bot/` 内进行，遵守第 1–2 节红线。

推荐阅读顺序：`AGENTS.md`（本文件）→ `docs/HANDOFF.md` → `docs/STATUS.md` → 根 `README.md` 与各模块 README → 需要时再看 `docs/SCHEMA.md`、`docs/OPS.md`（运维手册，须结合冻结状态阅读）。
