#!/bin/bash
set -e
S=/workspace/alert_dist_audit/stage; HP=/workspace/hl-probe; Q=/workspace/hl-unified/quant
chk(){ [ "$(md5sum < $1 | cut -d' ' -f1)" = "$(md5sum < $2 | cut -d' ' -f1)" ] || { echo "CHANGED since backup: $1"; exit 3; }; }
[ "$(md5sum < $HP/alerts.py | cut -d' ' -f1)" = a4dc2a63539775d92be1fc36bee49ea3 ] || { echo "live alerts.py changed"; exit 3; }
for f in $HP/alerts_config.json $HP/fusion_alerts.py $HP/fusion_alerts_config.json $Q/alerts.py $Q/cascade.py $Q/tests/test_alerts.py /workspace/shared/fusion/ALERTS.md; do chk $f $f.bak-20261029-r4; done
cp $S/alerts.py $HP/alerts.py
cp $S/alerts_config.json $HP/alerts_config.json
cp $S/fusion_alerts.py $HP/fusion_alerts.py
cp $S/fusion_alerts_config.json $HP/fusion_alerts_config.json
cp $S/quant_alerts.py $Q/alerts.py
cp $S/cascade.py $Q/cascade.py
cp $S/qtests/test_alerts.py $Q/tests/test_alerts.py
mkdir -p $HP/tests && cp $S/ptests/test_r4_reach.py $HP/tests/test_r4_reach.py
cp $S/ALERTS.md /workspace/shared/fusion/ALERTS.md
for f in $HP/alerts.py $HP/fusion_alerts.py $Q/alerts.py $Q/cascade.py; do python3 -m py_compile $f; done
python3 -c "import json;[json.load(open(f)) for f in ('$HP/alerts_config.json','$HP/fusion_alerts_config.json')]"
echo DEPLOYED
