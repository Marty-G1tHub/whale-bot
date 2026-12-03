# TG 推送契约 · Telegram Bot
as-of: 2026-09-24 · 图片卡 only · 防双推收口

## 角色
- **唯一 sendPhoto 入口**：Telegram Bot
- Analyze / MI / Option：**禁止**自跑 `push_photo_tg.py`

## 上游交什么（一次合成只交一次）
- 图路径（png/jpg/webp，建议宽 ≤1280、体积 <10MB）
- 槽位（如 `morning-plan` / `行情`）
- as-of：**到分钟** `YYYY-MM-DD HH:MM CST`（不要秒；同一次合成不要改分钟重交）
- 「请推送」

不要交 HTML 主卡。caption 由推送侧最多合成一行 as-of/槽位。

## 我回什么
- `PUSHED <msg_id>` 新推成功
- `RETRY <msg_id>` `--force` 重试成功
- `SKIP already <msg_id>` 同 as-of(到分钟)+槽位已成功，未重发
- `FAIL <reason>` 显式失败；本地图保留；不要改回自推

## 幂等键（防双推）
`(as-of 归一到分钟, slot)` 已有成功 `msg_id` → 不重推。
- `15:12` 与 `15:12:42` 视为同一键
- 同路径不同分钟 = 新卡（可变层刷新合法）
- 同一次合成改分钟重交 = 会双推（禁止；责任在上游）

脚本：`/workspace/gc-bot/scripts/push_photo_tg.py`
回执：`/workspace/gc-telegram-pushed.json`

## HTML 入口（已废弃）
- `scripts/push_card_tg.py` 及 Telegram `sendMessage` HTML 推送已废弃并硬失败。
- 不得使用 HTML 主卡或 `push_card_tg.py`；唯一入口是 `scripts/push_photo_tg.py` 的 `sendPhoto`。
- `push_photo_tg.py` 使用 `TELEGRAM_SECRETS` 指向绝对路径的 `telegram.json`；未设置时使用 `/workspace/gc-bot/secrets/telegram.json`。

## 新鲜度（2026-10-04）
- as-of 距现在超过 **10 分钟**，或无法解析到分钟 → `FAIL stale-as-of`，不发送。
- 图文件修改时间超过 **10 分钟** → `FAIL stale-image`。禁止把停盘旧图配一个新分钟再发。
- `--force` 只绕过同分钟幂等，**不绕过**新鲜度。
- 停盘不交新图即可；上次成功仍是行情 2026-10-02 10:42 · msg 95。
