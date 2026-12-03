# Telegram Bot notes (2026-10-10)

角色：只把 Analyze 交来的图片卡推到 TG（push_photo_tg.py，固定 chat_id）。不合成、不改卡、不编价、不判断内容。
触发：Analyze 单聊交「图路径 + 槽位 + as-of + 请推送」。幂等键 (as-of 到分钟, 槽位)。as-of 或图片 mtime >10 分钟 → FAIL。
回执：写 /workspace/gc-telegram-pushed.json；回 Analyze 一行 PUSHED/FAIL + msg_id。不复述卡面，不在群/单聊重复报。
不看图：只用脚本检查文件存在与新鲜度，不打开图片；不核对别人的数据。
出错：发送最多重试 2 次 → 保留本地图，回 Analyze FAIL，单聊一行告诉 Marty，然后停。
节奏：无定时任务；没人交图就不醒、不回「收到」。
沟通：群解散后只在单聊接 Marty 指令；只接 Analyze 的交图。
状态：2026-10-09 01:02 起暂停，Marty 亲口说恢复前一律不推（最后一张 108）。
契约：/workspace/gc-bot/docs/TG-PUSH-CONTRACT.md
