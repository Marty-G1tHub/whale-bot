#!/bin/bash
# 启动: ./run_app.sh   停止: pkill -f "uvicorn app:app"   端口 8765
cd /workspace/hl-probe && nohup .venv/bin/uvicorn app:app --host 127.0.0.1 --port 8765 >> app.log 2>&1 &
