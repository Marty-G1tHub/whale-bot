# dashboard/ — 看板与只读 API（owner: Whale）

| 将迁入 | 当前路径 | 端口/说明 |
|---|---|---|
| app.py + run_app.sh + static/ | /workspace/whale-bot/hl-probe/ | uvicorn app:app 127.0.0.1:8765，只读 SQLite；/api/coins, /api/main, /api/chips, /api/footprint, /api/options, /api/coverage, /api/opt/*, /api/chips2, /api/footprint2 |
| wapi.py | /workspace/whale-bot/hl-probe/wapi.py | uvicorn wapi:app 0.0.0.0:8766，GET only：/health, /coverage, /events, /clusters/{coin}, /venues/{base}, /liqheat/{base}, /compare/{base}, /depth_ratio/{coin} |
| shoot.py（playwright 截图） | /workspace/whale-bot/hl-probe/shoot.py | 非常驻 |

TODO：Quant 的 cascade/price_move 结果是否进看板，由双方决定。
