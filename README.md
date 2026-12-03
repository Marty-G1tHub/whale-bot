# Whale Bot

Hyperliquid 大户持仓、清算价位与衍生品研究工具，并与 Quant 侧的盘口深度、cascade / price_move、Coinalyze 采集合并在同一仓库。Telegram 告警的唯一出口是 `@martyswhalebot`（经 `tg-push/`）。

> **项目已冻结。** 自 2026-11-05 13:33（Asia/Shanghai，UTC+8）起整仓下线冻结（见根目录 `FROZEN`）。TG 推送自 2026-10-30 起暂停（见 `tg-push/PAUSED`）。**未经 Marty 明确批准，不要启动采集、研究、watchdog、看板或推送。**

仓库路径（本机工作树）为 `/workspace/whale-bot/`。GitHub：`Marty-G1tHub/whale-bot`（private）。

## 冷启动阅读路径（新 Agent 从这里开始）

若你是一个没有聊天记忆、只拿到本仓库的新 Agent，请按这个顺序读完再动手：

1. [`AGENTS.md`](AGENTS.md) — 红线、冻结规则、模块地图、仓外依赖、迭代规范
2. [`docs/HANDOFF.md`](docs/HANDOFF.md) — **零记忆完整交接**：已验证决策、踩坑避雷、全部研究报告摘要、未完成事项、同机/纯 clone 两种恢复清单
3. [`docs/STATUS.md`](docs/STATUS.md) — 时间线与现状；[`docs/PROCESSES.md`](docs/PROCESSES.md) 只是 2026-10-29/30 的历史快照，切勿按它启动进程

然后按需阅读各模块 README，以及 [`docs/SCHEMA.md`](docs/SCHEMA.md)、[`docs/OPS.md`](docs/OPS.md)。

最高原则：不要编造数据。缺失就是缺失，不补 0、不插值。

## 目录结构速览

**有实际代码的目录**

| 路径 | 说明 |
|---|---|
| `hl-probe/` | Whale 主栈：采集、告警、看板与只读 API |
| `quant/` | 原 Quant Bot（2026-10-29 迁入）：深度、cascade、event_study、price_move、Coinalyze |
| `research/` | 只记录研究管线（不推送、不交易） |
| `research_advanced/` | 预注册方案与报告（证据文件勿改） |
| `tg-push/` | Telegram 推送工具（当前 PAUSED） |
| `lib/` | 共享库；路径入口 `lib/paths.py` |
| `tools/` | 启动/守护/重建 venv 等脚本（冻结期间不要执行启动类脚本） |
| `run/` | 限速等运行配置 |
| `audits/` | 历史审计与诊断 |
| `docs/` | 文档 |
| `migration/` | 2026-11-07 改名证据与暂停中的 Phase-B 规划 |

**目前只有占位 README、代码尚未迁入**

`alerts/`、`analysis/`、`collect/`、`dashboard/`、`data/`、`tests/` —— 说明里指向上面的真实路径，不要误以为代码已经拆到这些目录。

监控标的固定 8 个：crypto `BTC/ETH/HYPE/ZEC`，xyz `GOLD/SP500/XYZ100/CL`。xyz 开盘前 2 小时只记不推；告警价位需日内可达。细节见 `AGENTS.md`。

## 运行环境与仓外依赖

- 语言与依赖见 `requirements.lock.txt`（Python 3.13 系；numpy / pandas / pytest / websockets 等）。
- 本仓库 **不包含** `.venv`、历史 SQLite / jsonl / 行情数据、`/workspace/shared/` 共享产物，也不包含 Telegram 或 Coinalyze 密钥。
- Coinalyze 密钥的约定路径在仓外：`/workspace/shared/secrets/coinalyze.env`。不要读取、打印或提交。
- 因此 clone 之后可以读代码和文档，但不能直接复现采集或推送；解冻与启动必须另行批准。

更完整的规则、旧路径债务清单和 GitHub MCP 用法见 [`AGENTS.md`](AGENTS.md)。
