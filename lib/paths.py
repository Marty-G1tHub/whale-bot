"""Whale Bot 路径常量。walk-up 自动定位含本文件的 hl-unified 根。
所有可执行代码统一通过此模块派生路径。任何目录搬迁只改这个文件（或文件自身 __file__）。"""
import os

# 本文件固定位于 <whale-bot>/lib/paths.py，__file__ 即指向本模块。
# 从本文件位置上溯两层即 hl-unified 根。与调用方 cwd 无关。
ROOT      = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

HL_PROBE  = os.path.join(ROOT, "hl-probe")
TG_PUSH   = os.path.join(ROOT, "tg-push")
RS_ADV    = os.path.join(ROOT, "research_advanced")
AUDITS    = os.path.join(ROOT, "audits")
LIB       = os.path.join(ROOT, "lib")
QUANT     = os.path.join(ROOT, "quant")
RESEARCH  = os.path.join(ROOT, "research")
RUN       = os.path.join(ROOT, "run")

HL_DB     = os.path.join(HL_PROBE, "data", "hl.db")
WHALE_DB  = os.path.join(HL_PROBE, "data", "whale.db")

# 跨 bot 共享目录：默认 /workspace/shared，环境变量 WHALE_SHARED 优先。
# 本项目不主动搬动 shared。所有下游路径（whale、depth、fusion、coinalyze、ranges）都由此派生，
# wsnap 输出中的 pointer 字段同样使用 WHALE_SHARED（跟随 env，不写死）。
SHARED    = os.environ.get("WHALE_SHARED", "/workspace/shared")

TG_PUSH_PY   = os.path.join(TG_PUSH, "push_photo_tg.py")
TG_SECRET    = os.path.join(TG_PUSH, "secrets", "telegram.json")
TG_PAUSED    = os.path.join(TG_PUSH, "PAUSED")

HLRATE_CFG   = os.path.join(RUN, "hlrate_config.json")
HLRATE_STATE = os.path.join(RUN, "hlrate_state.json")

DAILY_RANGE_CACHE = os.path.join(SHARED, "ranges", "daily_range.json")
