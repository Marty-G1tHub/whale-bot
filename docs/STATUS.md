# STATUS.md — 项目时间线与现状

所有时间均为 Asia/Shanghai（UTC+8），除非原文另有时区。完整交接与研究成果见 [`HANDOFF.md`](HANDOFF.md)；红线见 [`../AGENTS.md`](../AGENTS.md)。

## 现状（以本文件为准）

- **整仓冻结中**：自 2026-11-05 13:33 起下线冻结，证据为仓库根目录 `FROZEN`。
- **TG 推送暂停中**：自 2026-10-30 00:58 起，证据为 `tg-push/PAUSED`。冻结前已将 `alerts_config.json` 的 `push.enabled`、`fusion_alerts_config.json` 的 `live` 设为关闭；`push_photo_tg.py` 检测到 `PAUSED` 会直接 SKIP。
- **不要按旧进程表启动服务。** [`docs/PROCESSES.md`](PROCESSES.md) 记录的是 2026-10-29/30 的常驻进程快照（含当时的 PID 与后续同日更新），**不是**当前应运行的清单，也未写入 2026-11-05 的整仓冻结。
- 工作树里通常没有 `.venv`，也没有随仓库分发的历史数据库或 `/workspace/shared/` 数据。
- Phase-B（B3–B7 内部重构）仍暂停，见 `migration/2026-11-07/phaseB/PLAN.md`。
- 解冻、恢复推送、启动采集/研究/watchdog/看板，都必须有 Marty 的明确批准。

## 时间线

| 时间 | 事件 |
|---|---|
| 2026-10-29 | 将原 `/workspace/quant-bot/fusion` 迁入本项目 `quant/`，由 Whale 侧按 `quant/ctl.sh` 运维。当时仓库根目录仍叫规划名「hl-unified」，根 README 曾写成“骨架草案、代码尚未迁移”——该口径已过时。交接细节见 `docs/history/QUANT_HANDOFF_2026-10-29.md`（其中账号类信息已脱敏）。 |
| 2026-10-30 00:58 | Marty 要求暂停所有 TG 推送，累计数据做研究；写入 `tg-push/PAUSED`。同日只记录研究管线 v1 预注册于 `research_advanced/preregistration.md`（及其 sha256，勿改）。 |
| 2026-11-05 13:33 | Marty 要求项目下线冻结，写入根目录 `FROZEN`。此后默认不启动任何业务进程。 |
| 2026-11-07 | 工作树由 `/workspace/hl-unified` 改名为 `/workspace/whale-bot`。证据在 `migration/2026-11-07/`。部分业务文件中的旧绝对路径（`/workspace/hl-probe`、`/workspace/tg-push`）当时未一并修改，清单见 `AGENTS.md`。 |
| 2026-12-03 | 将源码、文档与小配置脱敏后迁至 GitHub 私有仓库 `Marty-G1tHub/whale-bot`，供已授权的 Agent 经 git 或 GitHub MCP 只读拉取并在批准范围内迭代。数据、密钥、venv 与运行态不入库。 |

更细的模块说明见根 [`README.md`](../README.md) 与 [`AGENTS.md`](../AGENTS.md)；字段字典见 [`SCHEMA.md`](SCHEMA.md)；Quant 运维手册见 [`OPS.md`](OPS.md)（阅读时须结合本节冻结状态，勿直接执行启动步骤）。
