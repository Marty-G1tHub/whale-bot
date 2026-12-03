#!/bin/bash
set -u
_WD="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
_whale_root=""
_d="$_WD"
for _ in 1 2 3 4 5 6; do
  if [ -f "$_d/lib/paths.sh" ]; then _whale_root="$_d"; break; fi
  _d="$(cd -- "$_d/.." && pwd)"
done
unset _WD _d
if [ -z "$_whale_root" ]; then echo "ERROR: cannot locate lib/paths.sh" >&2; exit 1; fi
source "$_whale_root/lib/paths.sh"
unset _whale_root
echo "Whale_ROOT=$Whale_ROOT"
echo "Whale_HL_PROBE=$Whale_HL_PROBE"
echo "Whale_PY=$Whale_PY"
echo "Whale_PROBE_PY=$Whale_PROBE_PY"
echo "Whale_LIB=$Whale_LIB"
echo "Whale_RUN=$Whale_RUN"
echo "Whale_RESEARCH=$Whale_RESEARCH"
echo "Whale_QUANT=$Whale_QUANT"
echo "Whale_SHARED=$Whale_SHARED"
echo "Whale_TG_PUSH=$Whale_TG_PUSH"
