# tests/ — 测试

| 现有测试 | 当前路径 | owner |
|---|---|---|
| test_alerts / test_cascade / test_depthbins / test_event_study / test_price_move / test_whale_io | /workspace/whale-bot/quant/tests/（另有 test_coinalyze、test_logcap） | Quant |
| （Whale 侧暂无单测目录） | /workspace/whale-bot/hl-probe | Whale — TODO |

计划新增：`test_schema_contract.py`——对 docs/SCHEMA.md 列出的每个共享产物读取真实最新文件，校验必填键、类型、null 规则（缺失=null 不为 0）、ts 为 UTC ms。只读，不触碰生产进程。TODO。
