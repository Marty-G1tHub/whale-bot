# Whale Bot 目录归并迁移记录（阶段 A）

- **执行日期**：2026-11-07 CST（Asia/Shanghai）
- **执行人**：Whale Bot（按 Cleaner Bot 复核意见执行）
- **目标**：将顶层分散的 6 个 Whale Bot 工作目录归并到唯一顶层 `/workspace/hl-unified/` 下
- **阶段**：A（原样 mv，不改任何文件内容，不改任何代码）

## 顶层映射（源 → 目标）

| 源路径 | 目标路径 | 大小 | 状态 |
|---|---|---|---|
| `/workspace/hl-probe/` | `/workspace/hl-unified/hl-probe/` | 2.9G | OK |
| `/workspace/tg-push/` | `/workspace/hl-unified/tg-push/` | 156K | OK |
| `/workspace/research_advanced/` | `/workspace/hl-unified/research_advanced/` | 48K | OK |
| `/workspace/gold_liq_diag/` | `/workspace/hl-unified/audits/gold_liq_diag/` | 500K | OK |
| `/workspace/alert_dist_audit/` | `/workspace/hl-unified/audits/alert_dist_audit/` | 8.7M | OK |
| `/workspace/hl-unified/` | （自身原位不动） | 97M | OK |

执行方式：`mv -T` 原子 rename（同分区），不使用 rsync 复制+删源。
执行时间：2026-11-07T04:18:41+08:00（5 个 mv 在同一秒完成）。

## 保留原位的共享/他人目录

- `/workspace/shared/`：完全原位。代码中将通过 env `WHALE_SHARED`（默认 `/workspace/shared`）引用，阶段 B 参数化时处理。
- `/workspace/stock-bot/`：Marty 禁读写，未碰。
- `/workspace/BLOCKERS.csv*`、`/workspace/blockers_add.py`：跨 bot 共享登记表，Whale Bot 不是 owner，不动。
- 其他非 Whale Bot 目录（RithmExpress、skyline-relay、tracewing、noir-audit、rwatch、carplus_spotify、xvideo 等）均不动。

## 冻结证据原封不动

- `/workspace/hl-unified/FROZEN`：内容仍是 `2026-11-05T13:33:00+08:00 Marty 要求项目下线冻结`，未改。
- `/workspace/hl-unified/tg-push/PAUSED`：未改，Telegram 推送继续不能执行。
- `/workspace/hl-unified/research_advanced/preregistration.md`：原样 mv，未编辑。
- `/workspace/hl-unified/research_advanced/preregistration.sha256`：原样 mv，**未重算、未覆盖**。仍是 2026-10-30 冻结证据。

## 校验前后对比

### 迁移前（真实基线，从 /workspace 跑 sha256sum -c）

见 `baseline_before.sha256.verify.txt`，全部 8 条 OK。

### 迁移后（仅 mv 完成，未改任何代码，从 /workspace 跑 sha256sum -c）

见 `after_move_only.sha256.verify.txt`。

- `research_advanced/preregistration.md`：**FAILED open or read**（旧相对路径已不存在；新路径为 `hl-unified/research_advanced/preregistration.md`）
- `hl-unified/research/common.py`：OK
- `hl-unified/research/eval.py`：OK
- `hl-unified/research/rs_delever.py`：OK
- `hl-unified/research/rs_gamma.py`：OK
- `hl-unified/research/rs_markout.py`：OK
- `hl-unified/research/rs_volcard.py`：OK
- `hl-unified/research/ctl.sh`：OK

**说明**：原 `preregistration.sha256` 的相对路径以 `/workspace` 为基准。`research_advanced/` 目录被移到 `hl-unified/` 下之后，原 sha256 中列的 `research_advanced/preregistration.md` 路径不再存在，因此这一条无法从 `/workspace` 校验。文件本身内容未变（保存在新路径 `hl-unified/research_advanced/preregistration.md`），校验 FAIL 是**路径变化**导致，**不是内容变化**。其他 7 个文件路径里本来就以 `hl-unified/research/...` 开头，迁移后路径未变，仍 OK。

## 迁移前后进程状态

- 项目自 2026-11-05 冻结起即无任何相关进程运行
- 迁移前 `pgrep -af 'rs_volcard|rs_delever|rs_gamma|rs_markout|hlmain|collector|depth_collector|opt_collector|coinalyze_collector|push_photo_tg|push_card_tg|watchdog|boot\.sh|rebuild_venvs|r3_monitor'` 无输出
- 迁移过程未启动/恢复任何进程，未发送任何推送
- 迁移完成后继续保持冻结，等 Cleaner Bot 阶段 B 确认后再修改代码

## 后续阶段

- 阶段 B（待 Cleaner Bot 确认）：逐模块参数化可执行代码中的绝对路径，使用 `hl-unified/lib/paths.py` + `lib/paths.sh`。修改后 `hl-unified/research/common.py` 等文件的 sha256 会改变，届时原 `preregistration.sha256` 对应条目会从 OK 变为 FAIL，并在此文档追加原因说明。

## 校验文件清单

- `baseline_before.sha256.verify.txt`：迁移前基线验证输出（全部 OK）
- `after_move_only.sha256.verify.txt`：仅 mv 之后的真实校验输出（含 1 条预期 FAIL）

---

## 阶段 B0+B2（路径模板 + 7 个 bash 脚本参数化，2026-11-07）

Cleaner Bot 复核放行 B0+B2 only，**未放行业务 Python 代码修改**。

### B0：模板安装

- 新文件：`hl-unified/lib/paths.py`（1623B，从 `phaseB/paths.py.template` 原样 cp）
- 新文件：`hl-unified/lib/paths.sh`（499B，从 `phaseB/paths.sh.template` 原样 cp）
- 不存在则创建原则：均在 `lib/paths.py`、`lib/paths.sh` 不存在时才落（已确认）

### B2：7 个 bash 脚本参数化

修改的 7 个文件（每个 +13 行）：

- `hl-unified/tools/boot.sh`
- `hl-unified/tools/watchdog.sh`
- `hl-unified/tools/rebuild_venvs.sh`
- `hl-unified/research/ctl.sh`
- `hl-unified/quant/ctl.sh`
- `hl-unified/hl-probe/start_all.sh`
- `hl-unified/hl-probe/run_app.sh`

每个文件在 shebang 后**立即**插入一段 walk-up bootstrap：从脚本自身位置往上最多 6 层查找 `lib/paths.sh`，找到即 `source`，找不到 `exit 1`。所有旧 `/workspace/hl-probe/...` 改 `$Whale_HL_PROBE/...`，`/workspace/hl-unified/...` 改对应 `$Whale_*` 变量。注释中含旧路径的描述性文本按 Cleaner 规则保留。

修改前原文件备份：`phaseB/backup_scripts_before/...`（保留 mtime）。

### 验证结果

详见 `phaseB/bash_verify.txt`：

- 7 个 bash 文件 `bash -n` 全部 OK
- `paths.py` 常量后验：`ROOT=/workspace/hl-unified`、`SHARED=/workspace/shared`、`HL_DB=.../hl-probe/data/hl.db`、`WHALE_DB=.../hl-probe/data/whale.db`、`TG_PUSH_PY=.../tg-push/push_photo_tg.py`，全部 assert 通过
- `PYTHONPYCACHEPREFIX=migration/2026-11-07/phaseB/pycache`，`lib/__pycache__` 为零，pycache 落在 migration 下
- bash walk-up 派生验证：在真实位置与 `/tmp/wtest/` 模拟位置均能正确 source lib/paths.sh 并派生全部 `$Whale_*` 变量
- 业务 Python 保持未改，唯一被改动的可执行代码就是上述 7 个 bash 脚本
- 未启动/恢复任何进程，未触发任何推送，未读取 secrets，未改 `.md`/`.bak`/`FROZEN`/`PAUSED`/`stage/`

### 后续批次

等 Cleaner Bot 放行下一批（B3 research/quant Python、B4 hl-probe Python、B5 tg-push、B6 嵌套与 tests、B7 audits）。
