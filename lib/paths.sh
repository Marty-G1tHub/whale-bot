#!/usr/bin/env bash
# Whale Bot 路径常量（shell 同源）。被 bash 脚本 source。
Whale_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
Whale_HL_PROBE="$Whale_ROOT/hl-probe"
Whale_TG_PUSH="$Whale_ROOT/tg-push"
Whale_LIB="$Whale_ROOT/lib"
Whale_RUN="$Whale_ROOT/run"
Whale_RESEARCH="$Whale_ROOT/research"
Whale_QUANT="$Whale_ROOT/quant"
Whale_SHARED="${WHALE_SHARED:-/workspace/shared}"
Whale_PY="$Whale_ROOT/.venv/bin/python"
Whale_PROBE_PY="$Whale_HL_PROBE/.venv/bin/python"
