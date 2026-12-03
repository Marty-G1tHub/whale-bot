# 阶段 B：路径参数化精确改动作清单（Cleaner review 修订版）

本版本依据 Cleaner Bot 编码阶段 review 逐条修订。分批执行，每批跑完本批次的语法/编译验证后再进下一批。

## 0. 唯一来源 `hl-unified/lib/paths.{py,sh}`

- 两个新模板在同目录（phaseB/paths.{py,sh}.template），B0 落到 `hl-unified/lib/paths.py`、`paths.sh`
- **walk-up 推导根**：模板内部就通过 `os.path.dirname(os.path.dirname(os.path.abspath(__file__)))` 定位 hl-unified 根（因为 paths.py 永远在 `<root>/lib/paths.py`），与调用方 cwd 无关。
- 调用方**不能再用“一层 dirname”**；必须统一用下面的 **walk-up** 引导片段定位 lib 并插入 sys.path。仓库中旧的一层 dirname 写法都被替换为这种片段。
- 跨 bot 共享目录 `SHARED = os.environ.get("WHALE_SHARED", "/workspace/shared")`。**wsnap 输出 JSON 中的 pointer 字符串字段（既有点位"/workspace/shared/whale/coverage.json#coins.<COIN>"）也跟随 WHALE_SHARED**（与 SHARED 同源，不写死）；这与共享目录的物理位置保持一致。
- preregistration.sha256 永远不动。

## 1. 统一 walk-up 引导片段（替换所有现存“一层 dirname”写法）

**Python 端**（要替换现有 `sys.path.insert(0, "/workspace/hl-unified/lib")` 这类硬编码）：

```python
import os, sys
def _whale_find_root(start):
    d = os.path.abspath(start)
    for _ in range(6):
        if os.path.isfile(os.path.join(d, "lib", "paths.py")):
            return d
        parent = os.path.dirname(d)
        if parent == d: break
        d = parent
    raise RuntimeError("cannot locate hl-unified root from " + start)
_root = _whale_find_root(os.path.dirname(os.path.abspath(__file__)))
_lib  = os.path.join(_root, "lib")
if _lib not in sys.path: sys.path.insert(0, _lib)
import paths as _P
```

适用范围：
- `hl-unified/hl-probe/*.py`
- `hl-unified/hl-probe/probe_opt/db.v1.py`（默认**不改**，仅当出现“必须改”时例外，见第 5 节排除清单）
- `hl-unified/hl-probe/tests/test_r4_reach.py`（最多 6 层 walk-up 足够：tests → hl-probe → hl-unified）
- `hl-unified/research/*.py`
- `hl-unified/quant/*.py`
- `hl-unified/quant/tools/*.py`
- `hl-unified/quant/tests/*.py`
- `hl-unified/run/*.py`
- `hl-unified/tools/*.py`
- `hl-unified/lib/hlrate.py`、`dailyrange.py`：paths.py 同目录，直接 `import paths as _P` 即可，不需要 sys.path 引导。
- `hl-unified/tg-push/*.py`：6 层 walk-up 仍然适用（tg-push → hl-unified）。

**Bash 端**（被 source，不是被执行）：在文件**第一行 shebang 之后立即 source**（替代之前的“set -u 之后”）：

```bash
# Bash bootstrap: walk up to find lib/paths.sh from this script's location
_BASH_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
_d="$_BASH_DIR"
for _ in 1 2 3 4 5 6; do
  [ -f "$_d/lib/paths.sh" ] && { source "$_d/lib/paths.sh"; break; }
  _d="$(cd -- "$_d/.." && pwd)"
done
unset _BASH_DIR _d
# 之后可用 $Whale_ROOT / $Whale_HL_PROBE / $Whale_PY / $Whale_PROBE_PY / $Whale_LIB / $Whale_RUN / $Whale_RESEARCH / $Whale_QUANT / $Whale_SHARED
```

适用于：
- `tools/{boot,watchdog,rebuild_venvs}.sh`
- `research/ctl.sh`、`quant/ctl.sh`
- `hl-probe/{start_all,run_app}.sh`

## 2. 分批执行清单

### B0 准备（先落模板，不改业务代码）
- 落 `hl-unified/lib/paths.py`、`paths.sh`（内容即模板）

### B1 lib 同目录（paths 已有，最简单）
- `lib/hlrate.py`：`DIR = "/workspace/hl-unified/run"` → `_P.RUN`；`hlrate_config.json` 引用 → `_P.HLRATE_CFG`
- `lib/dailyrange.py`：`PATH = "/workspace/shared/ranges/daily_range.json"` → `_P.DAILY_RANGE_CACHE`

验证：`python -m py_compile lib/hlrate.py lib/dailyrange.py`（不要 import，hlrate 顶层有日志）

### B2 bash 脚本
- `tools/boot.sh`、`tools/watchdog.sh`、`tools/rebuild_venvs.sh`：按第 1 节模板加 source，替换绝对 `T=/workspace/hl-unified/tools`、内部 `/workspace/hl-unified/...`、`/workspace/hl-probe/start_all.sh` 引用为 `$Whale_*`
- `research/ctl.sh`、`quant/ctl.sh`：加 source；`PY="$Whale_PY"`
- `hl-probe/start_all.sh`、`hl-probe/run_app.sh`：加 source；`cd "$Whale_HL_PROBE"`；内部 `/workspace/hl-unified/quant/ctl.sh` 改 `$Whale_QUANT/ctl.sh`

验证：`bash -n` 全部通过；不实际运行。

### B3 research/quant 顶层
- `research/common.py`、`research/eval.py`、`research/rs_*.py`：加 walk-up 引导；常量替换为 `_P.HL_DB`、`_P.WHALE_DB`、`os.path.join(_P.SHARED, "coinalyze")`、`os.path.join(_P.SHARED, "depth", "latest")`
- `quant/cascade.py`、`alerts.py`、`coinalyze_collector.py`、`depth_collector.py`、`event_study.py`、`fetch_binance_hist.py`、`imbalance_check.py`、`price_move.py`、`price_move_live.py`、`run_crosscheck.py`、`whale_io.py`：加 walk-up；常量替换为 `_P.*`
  - `fetch_binance_hist.py` 写到自身 `quant/data/binance_hist/`，用 `os.path.dirname(os.path.abspath(__file__))`（不需要 _P.SHARED）
  - `depth_collector.py` 的 `--out` 默认改为 `default=os.path.join(_P.SHARED, "depth")`
  - `coinalyze_collector.py` 的 `KEY_FILE` 仍读 `/workspace/shared/secrets/coinalyze.env`（**路径引用**参数化为 `_P.SHARED` 派生，**不读 secret 内容**）
  - `price_move_live.py` 中 `DEPTH = os.environ.get("PM_DEPTH_DIR", ...)` 默认值改 `os.path.join(_P.SHARED, "depth")`，`OUT` 默认值改 `_P.SHARED + "/fusion/alerts.jsonl"`（env 仍优先）
- `quant/tools/health_snapshot.py`、`quant/tests/test_reopen_guard.py`：同 walk-up

验证：`python -m py_compile research/*.py quant/*.py quant/tools/*.py quant/tests/*.py`；不做 import（research/quant 无 __init__，部分文件 import 即 poll）。

### B4 hl-probe 顶层
- `db.py`、`cryptoview.py`、`wcommon.py`、`wevents.py`、`wsnap.py`、`wflow.py`、`wmetrics.py`、`wreadme.py`、`fusion_alerts.py`、`fusion_price.py`、`alerts.py`、`collector.py`、`hlmain.py`、`reach.py`、`cexcol.py`、`app.py`、`wapi.py`、`opt_collector.py`、`compute.py`、`pushquota.py`：加 walk-up；常量替换 `_P.HL_DB`、`_P.WHALE_DB`、`os.path.join(_P.SHARED, ...)`、`_P.TG_PUSH_PY`、`_P.TG_SECRET`、`_P.HLRATE_CFG`

  - `wreadme.py` 中的 `TEXT = r"""..."""` 显示文档含 `/workspace/shared/whale/`，这是给用户看的描述字符串而非运行时路径，但保持跟随 SHARED 更准，改为 `TEXT = "# Whale Bot 数据输出 (%s/whale/)..."` 用 `% _P.SHARED` 注入；如改动过大，保留原文字符串**属可接受**（文本只是输出说明）。
  - `wsnap.py` 中 `coverage_pointer="/workspace/shared/whale/coverage.json#coins.{coin}"` 改为 `coverage_pointer=os.path.join(_P.SHARED, "whale", "coverage.json") + "#coins." + coin`，与 SHARED 同源。**pointer 是文档字符串但跟随 SHARED**，与契约一致。
  - `reach.py` 是 Cleaner Bot **点名必改**：`sys.path.insert(0, "/workspace/hl-unified/lib")` 必改。
  - `probe_opt/db.v1.py`：默认**不改**（历史文件名 .v1，不在启动链路上）

验证：`cd hl-probe && .venv/bin/python -m py_compile *.py`；不做 import。但**白名单安全导入**：`db.py`、`cryptoview.py`、`reach.py`、`wcommon.py`、`fusion_price.py` 各跑 `import {module}; print({module}.HL_DB / .WDB / .DEPTH_DIR / .FLOW)`，仅打印常量无副作用（在冻结状态 DB 不存在时只显示路径，不会尝试连接，因为只读取常量）。这些属“白名单纯常量 import”。

### B5 tg-push
- `push_photo_tg.py`：
  - `TG_PUSH_HOME = Path(os.environ.get("TG_PUSH_HOME", "/workspace/tg-push"))` 改为：
    ```python
    _here = Path(__file__).resolve().parent
    _root = _here.parent
    _lib  = _root / "lib"
    if _lib.is_dir() and str(_lib) not in sys.path: sys.path.insert(0, str(_lib))
    try:
        import paths as _P
        _default_home = Path(_P.TG_PUSH)
    except ImportError:
        _default_home = _here  # 尽可能回退到脚本自身所在目录
    TG_PUSH_HOME = Path(os.environ.get("TG_PUSH_HOME", str(_default_home)))
    ```
  - 注释里 `/workspace/tg-push/README.md` 是描述文本，保留
- **`push_card_tg.py`：Cleaner 确认无路径，无需改**

验证：`cd tg-push && python3 -m py_compile push_photo_tg.py`（用系统 python3 即可，无 venv 依赖）

### B6 嵌套与 tests
- `hl-probe/tests/test_r4_reach.py`（最多 6 层 walk-up 足够：tests → hl-probe → hl-unified）
- `quant/tools/health_snapshot.py`
- `quant/tests/test_reopen_guard.py`
- `hl-probe/probe_opt/db.v1.py`：**默认不改**（历史代码，不在启动链路）

### B7 audits 顶层

**排除清单（Cleaner 指示）**：
- `audits/**/stage/**` 全部不动
- 所有 `*.pre-*`、`.bak*` 不动
- 历史 `probe_opt/*.v1` 默认不改

**audits 顶层逐文件明确**：

- `audits/gold_liq_diag/an.py`：单文件使用 `sys.path.insert(0, '/workspace/hl-probe')` + `sqlite3.connect("file:/workspace/hl-probe/data/hl.db?mode=ro")` + `/workspace/gold_liq_diag/rows.json`。
  - 修改方式：在文件顶部加 walk-up，路径派生自 `_P.HL_DB`；输出文件路径改为 `os.path.join(os.path.dirname(os.path.abspath(__file__)), "rows.json")`（写到自身目录即可，避免依赖旧路径）。
- `audits/alert_dist_audit/*.py`：要逐文件明确列出（编阶段 B7 时 Cleaner Bot 与 Whale Bot 双方过一遍清单后再统一动手），stage/ 与 .pre-* 与 .bak 跳过

### B8 新 sha256 记录

- 重跑：
  ```
  cd /workspace && sha256sum -c hl-unified/research_advanced/preregistration.sha256 \
    | tee hl-unified/migration/2026-11-07/after_phaseB.sha256.verify.txt
  ```
- 把 after_phaseB.sha256.verify.txt 内容**追加**到 `hl-unified/migration/2026-11-07/MIGRATION.md`，新加段落 `# 阶段 B 后复核`。
- FAIL 条目逐条注明原因（路径参数化）与受影响文件相对路径。
- 原 `preregistration.sha256` 永远不改不覆盖。

## 3. 不改文件（Cleaner 红线）

- 任何 `.md` 文档原文（`hl-unified/docs/*.md`、`*/README.md`、`research_advanced/preregistration.md`、`research_advanced/report.md`、新 `MIGRATION.md` 例外：仅追加）
- 任何 `.bak*`、`*.pre-*`
- `hl-unified/FROZEN`、`hl-unified/tg-push/PAUSED`
- `hl-unified/research_advanced/preregistration.sha256`
- 任何 `secrets/*.{json,env}` 的**内容**（只是参数化引用路径，绝不读取或修改内容）
- `audits/**/stage/**`（历史 stage 代码）
- `hl-probe/probe_opt/db.v1.py`（历史 v1 文件）
- `tg-push/push_card_tg.py`（Cleaner 确认无路径）
- `hl-unified/migration/2026-11-07/` 下已有文件的**非追加修改**（baseline/after 纯文本证据 retain 原文）

## 4. 受控 import 白名单（仅这些允许 import 验证）

Cleaner Bot 明确禁用：

- `run/r3_monitor.py`：模块顶层就连 DB，禁 import
- `tools/hl_rate_report.py`：无 `if __name__ == "__main__"` 守卫，禁 import
- `alerts.py`、`fusion_alerts.py`：顶层 `os.makedirs(...)`，禁 import 触发副作用

允许的白名单（纯读常量）：
- `db.py` → `print(db.DB)`
- `cryptoview.py` → `print(cryptoview.WDB)`
- `reach.py` → `print(reach.HL_DB)`（如定义了）
- `wcommon.py` → `print(wcommon.HLDB, wcommon.SHARED)`
- `fusion_price.py` → `print(fusion_price.FLOW)`

其余一律仅 `python -m py_compile`，不 import。

## 5. 排除清单

- `audits/**/stage/**`（历史 stage 重放代码，冻结）
- `*.pre-*`、`.bak*`
- `hl-probe/probe_opt/*.v1`（历史 v1）

## 6. 验证脚本总览

```bash
# bash syntax
for s in tools/{boot,watchdog,rebuild_venvs}.sh research/ctl.sh quant/ctl.sh \
         hl-probe/{start_all,run_app}.sh; do
  bash -n "$s" || echo "FAIL: $s"
done

# python compile (cd hl-unified)
.venv/bin/python -m py_compile lib/paths.py lib/hlrate.py lib/dailyrange.py \
  research/*.py quant/*.py quant/tools/*.py quant/tests/*.py \
  hl-probe/*.py tg-push/push_photo_tg.py \
  audits/gold_liq_diag/an.py

# 白名单纯常量 import
cd /workspace/hl-unified/hl-probe
.venv/bin/python -c "import db; print('DB', db.DB)"
.venv/bin/python -c "import cryptoview; print('WDB', cryptoview.WDB)"
.venv/bin/python -c "import wcommon; print('HLDB', wcommon.HLDB, 'SHARED', wcommon.SHARED)"
.venv/bin/python -c "import fusion_price; print('FLOW', fusion_price.FLOW)"

cd /workspace/hl-unified
.venv/bin/python -c "
import sys; sys.path.insert(0,'lib')
import paths
assert paths.HL_DB.endswith('/hl-unified/hl-probe/data/hl.db')
assert paths.WHALE_DB.endswith('/hl-unified/hl-probe/data/whale.db')
assert paths.TG_PUSH_PY.endswith('/hl-unified/tg-push/push_photo_tg.py')
assert paths.SHARED == '/workspace/shared'
print('paths OK')
"

# 不恢复任何进程/推送，停在编译/常量验证通过即可
```

## 7. 不会做的事

- 不改 .md 文档原文
- 不改 .bak / .pre-* / stage / probe_opt/*.v1
- 不动 secrets 文件/内容
- 不动 `/workspace/shared/`
- 不恢复任何进程、不触发推送
- 不删文件、不留根目录兼容 symlink
