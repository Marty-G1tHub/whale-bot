# tg-push：共享 Telegram 推送工具

原 GC 项目的 Telegram 推送管线，已从 gc-bot 中独立出来，供所有 bot 共用。
**合约是“只推图片”（sendPhoto）**：卡片 HTML 推送（`push_card_tg.py`）已废弃，调用会直接返回 FAIL；
目前没有纯文字推送，要发文字请写进 `--caption`。

## 目录
| 路径 | 说明 |
|---|---|
| `push_photo_tg.py` | 唯一推送入口：图片 → Telegram sendPhoto |
| `push_card_tg.py` | 已废弃（HTML sendMessage 被禁用），只输出 FAIL |
| `tg_html_sanitize.py` | HTML 文本清洗工具（stdin → stdout） |
| `templates/tg-html-template.md` | 卡片模板（历史参考） |
| `docs/TG-PUSH-CONTRACT.md`、`docs/telegram-bot-notes.md` | 推送合约与说明 |
| `secrets/telegram.json` | Bot token 与 chat_id（权限 600，勿打印/勿提交） |
| `state/gc-telegram-pushed.json` | 推送回执（幂等记录） |
| `state/gc-telegram-pushed.lock` | 并发锁 |
| `state/telegram-chats.json` | 已知会话（chat_id 列表） |

gc-bot/scripts 里的同名脚本是指向这里的软链接，旧的调用方式照常可用。

## 推图片
```bash
python3 /workspace/whale-bot/tg-push/push_photo_tg.py /path/card.png \
  --slot asia --as-of "2026-10-13 08:15" [--caption "文字说明"] [--force] [--dry-run]
```
参数：
- `image`（必填）：图片路径，非空、大小有上限
- `--slot`：时段名；与 `--as-of` 一起构成幂等键
- `--as-of`：格式 `YYYY-MM-DD HH:MM`（北京时间）；**超过 10 分钟 → FAIL stale-as-of**
- `--caption`：图片说明；不填时自动用 “slot · as-of”
- `--force`：只跳过幂等检查（允许重发），**不跳过**新鲜度检查
- `--dry-run`：读取密钥并检查，但不发送、不写回执

图片文件修改时间也必须在 10 分钟内，否则 FAIL stale-image。
输出：`PUSHED <msg_id>` / `RETRY <msg_id>` / `SKIP already <msg_id>` / `DRY-RUN ...` / `FAIL <原因>`（退出码非 0）。

## 推卡片 / 文字
- 卡片：已废弃。先把卡片渲染成 PNG，再用上面的命令推图片。
- 文字：没有单独入口，短文字放进 `--caption`。

## 环境变量
- `TELEGRAM_SECRETS`：密钥文件的绝对路径（覆盖默认值 `/workspace/whale-bot/tg-push/secrets/telegram.json`）
- `TG_PUSH_HOME`：工具根目录（默认 `/workspace/whale-bot/tg-push`）
- `TG_PUSH_STATE_DIR`：回执/锁目录（默认 `$TG_PUSH_HOME/state`）

## 示例（安全自检，不会真发）
```bash
python3 /workspace/whale-bot/tg-push/push_photo_tg.py /tmp/x.png --slot test --as-of "$(date '+%Y-%m-%d %H:%M')" --dry-run
```

## 推送 Bot 切换（2026-10-29 11:07 北京时间）

- 现用推送 bot：**Whale Bot `@martyswhalebot`**。`secrets/telegram.json` 的 `bot_token` 已换成新 bot，`chat_id` 不变；用 getMe 核实过 username 是 martyswhalebot。
- 旧 bot 的配置备份在 `secrets/telegram.json.bak-old-20261029`（权限 600）。旧 token 在 10-29 切换前已经失效（getMe 返回 401 Unauthorized，推测已被吊销或 /deletebot），所以只能留档，不能再用它调 API，旧消息也无法通过 API 删除。
- 所有推送方都通过 `push_photo_tg.py` 发送，每次发送都会重新读取 `secrets/telegram.json`，不会缓存 token：hl-probe `alerts.py`、`fusion_alerts.py`（它也转推 hl-unified `price_move_live.py` 的告警）。
- 切换后重启了 alerts.py（pid 1709821）和 fusion_alerts.py --live（pid 1709823）。
