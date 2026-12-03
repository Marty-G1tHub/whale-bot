#!/usr/bin/env python3
"""Image card → Telegram sendPhoto (owned by Telegram Bot).

Contract (2026-09-24, freshness 2026-10-04):
  Upstream hands: image path + slot + as-of + "请推送"
  We sendPhoto and reply: PUSHED <msg_id> | SKIP already <msg_id> | FAIL <reason>
  Idempotent on (as-of, slot). Same key already PUSHED → do not resend.
  as-of older than 10 minutes → FAIL stale-as-of (force does not bypass).
  Image mtime older than 10 minutes → FAIL stale-image (no new minute on an old file).
  Failure keeps the local image; never ask upstream to self-push.

Usage:
  python3 push_photo_tg.py IMAGE --slot SLOT --as-of ASOF [--caption TEXT]
                                 [--force] [--dry-run]
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import sys
import tempfile
import urllib.error
import urllib.request
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

CST = ZoneInfo("Asia/Shanghai")
TG_PUSH_HOME = Path(os.environ.get("TG_PUSH_HOME", "/workspace/tg-push"))
DEFAULT_SECRET = TG_PUSH_HOME / "secrets" / "telegram.json"
STATE_DIR = Path(os.environ.get("TG_PUSH_STATE_DIR", str(TG_PUSH_HOME / "state")))
RECEIPT = STATE_DIR / "gc-telegram-pushed.json"
LOCK = RECEIPT.with_suffix(".lock")
MAX_BYTES = 9_500_000  # Telegram photo soft limit ~10MB
MAX_CAPTION = 1024
MAX_FRESH_S = 600  # as-of and image mtime; handoff 2026-10-04


def fail(reason: str, code: int = 1) -> None:
    print(f"FAIL {reason}", file=sys.stderr)
    raise SystemExit(code)


def secret_path() -> Path:
    """Resolve the live secret path without putting credentials in source."""
    raw = os.environ.get("TELEGRAM_SECRETS")
    if raw:
        path = Path(raw)
        if not path.is_absolute():
            fail(f"TELEGRAM_SECRETS must be an absolute path: {path}")
        return path
    return DEFAULT_SECRET


def load_receipt() -> dict:
    try:
        return json.loads(RECEIPT.read_text(encoding="utf-8"))
    except Exception:
        return {}


def norm_asof(s: str | None) -> str | None:
    """Collapse as-of to minute precision so '15:12' and '15:12:42' collide."""
    if not s:
        return None
    s = str(s).strip()
    # YYYY-MM-DD HH:MM[:SS] ... → keep through minute
    m = re.match(r"^(\d{4}-\d{2}-\d{2}\s+\d{1,2}:\d{2})", s)
    if m:
        return m.group(1)
    return s



def parse_asof(s: str | None) -> datetime | None:
    """Parse a minute-precision CST as-of. Unparseable → None."""
    key = norm_asof(s)
    if not key:
        return None
    try:
        return datetime.strptime(key, "%Y-%m-%d %H:%M").replace(tzinfo=CST)
    except ValueError:
        return None


def freshness_fail(as_of: str | None, path: Path, now: datetime | None = None) -> str | None:
    """Reject a handoff that is too old to send.

    --force does not bypass this. A fresh minute stamped on a stale file
    is still stale-image, so a closed-session card cannot be rebroadcast.
    """
    now = now or datetime.now(CST)
    parsed = parse_asof(as_of)
    if parsed is None:
        return "stale-as-of"
    age = (now - parsed).total_seconds()
    if age > MAX_FRESH_S or age < -60:
        return "stale-as-of"
    try:
        mtime = datetime.fromtimestamp(path.stat().st_mtime, CST)
    except OSError:
        return "stale-image"
    if (now - mtime).total_seconds() > MAX_FRESH_S:
        return "stale-image"
    return None


def find_success(
    j: dict,
    as_of: str | None,
    slot: str | None,
    path: Path | None = None,
) -> dict | None:
    """Idempotent on (norm_asof(as_of), slot).

    Path fallback is ONLY used when as_of is missing — live maps reuse the
    same filename across different minutes, so path alone must not block a
    fresh as-of push.
    """
    if not slot:
        return None
    key = norm_asof(as_of)
    path_s = str(path) if path else None
    for e in reversed(j.get("sessions") or []):
        if e.get("kind") != "photo":
            continue
        if e.get("slot") != slot or not e.get("msg_id"):
            continue
        if e.get("status") not in (None, "pushed", "skip"):
            continue
        if key:
            if norm_asof(e.get("as_of")) == key:
                return e
            continue  # as-of present and different → not a match
        # no as-of: fall back to same path + slot
        if path_s and e.get("file") == path_s:
            return e
    return None


def load_secrets() -> tuple[str, int | str]:
    path = secret_path()
    if not path.is_file():
        fail(
            f"secrets file missing: {path} "
            "(set TELEGRAM_SECRETS to an absolute telegram.json path)"
        )
    try:
        sec = json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        fail(f"telegram secrets unreadable at {path}: {type(e).__name__}")
    if not isinstance(sec, dict):
        fail(f"telegram secrets must be a JSON object: {path}")
    token = sec.get("bot_token") or sec.get("token")
    chat = sec.get("chat_id")
    if not token:
        fail(f"missing bot_token in {path}")
    if chat is None or chat == "":
        fail(f"missing chat_id in {path}")
    return str(token), chat


def atomic_write(path: Path, text: str) -> None:
    """Replace path atomically using a temporary file in the same directory."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent)
    )
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except Exception:
        try:
            tmp.unlink()
        except FileNotFoundError:
            pass
        raise


@contextmanager
def receipt_lock():
    """Serialize receipt check, Telegram send, and receipt write."""
    LOCK.parent.mkdir(parents=True, exist_ok=True)
    with LOCK.open("a+") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def multipart(fields: dict[str, str], files: dict[str, tuple[str, bytes, str]]) -> tuple[bytes, str]:
    boundary = "----TgBotBoundary7MA4YWxk"
    body = bytearray()
    for k, v in fields.items():
        body.extend(f"--{boundary}\r\n".encode())
        body.extend(f'Content-Disposition: form-data; name="{k}"\r\n\r\n'.encode())
        body.extend(f"{v}\r\n".encode())
    for name, (filename, data, ctype) in files.items():
        body.extend(f"--{boundary}\r\n".encode())
        body.extend(
            f'Content-Disposition: form-data; name="{name}"; filename="{filename}"\r\n'.encode()
        )
        body.extend(f"Content-Type: {ctype}\r\n\r\n".encode())
        body.extend(data)
        body.extend(b"\r\n")
    body.extend(f"--{boundary}--\r\n".encode())
    return bytes(body), f"multipart/form-data; boundary={boundary}"


def send_photo(token: str, chat, path: Path, caption: str | None) -> int:
    data = path.read_bytes()
    suffix = path.suffix.lower()
    ctype = {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
        ".gif": "image/gif",
    }.get(suffix)
    if ctype is None:
        fail(f"unsupported image type {suffix or '(none)'}")
    fields = {"chat_id": str(chat)}
    if caption:
        fields["caption"] = caption[:MAX_CAPTION]
    body, ctype_h = multipart(fields, {"photo": (path.name, data, ctype)})
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendPhoto",
        data=body,
        method="POST",
        headers={"Content-Type": ctype_h},
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            out = json.load(resp)
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace")[:300]
        fail(f"HTTP {e.code} {raw}")
    except Exception as e:
        fail(f"{type(e).__name__}: {e}")
    if not out.get("ok"):
        fail(f"TG API not ok: {out}")
    return int(out["result"]["message_id"])


def record(
    path: Path,
    msg_id: int | None,
    slot: str | None,
    as_of: str | None,
    status: str,
    reason: str | None = None,
    retry: bool = False,
) -> None:
    now = datetime.now(CST)
    j = load_receipt()
    entry = {
        "file": str(path),
        "msg_id": msg_id,
        "at": now.isoformat(),
        "kind": "photo",
        "status": status,
    }
    if slot:
        entry["slot"] = slot
    if as_of:
        entry["as_of"] = as_of
    if reason:
        entry["reason"] = reason
    if retry:
        entry["retry"] = True
    j.setdefault("sessions", []).append(entry)
    if msg_id is not None:
        j["last_msg_id"] = msg_id
        j["last_at"] = now.isoformat()
    atomic_write(RECEIPT, json.dumps(j, ensure_ascii=False, indent=2) + "\n")


def main() -> None:
    ap = argparse.ArgumentParser(description="Telegram sendPhoto（幂等+新鲜度校验）。见 /workspace/tg-push/README.md")
    ap.add_argument("image", type=Path)
    ap.add_argument("--caption", default=None, help="one-line as-of/slot only")
    ap.add_argument("--slot", default=None)
    ap.add_argument("--as-of", dest="as_of", default=None)
    ap.add_argument(
        "--force",
        action="store_true",
        help="bypass idempotency only; does not bypass freshness",
    )
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    # 2026-10-30 Marty 要求暂停全部推送: 存在 PAUSED 文件时一律不发(只记录), 删除该文件即恢复.
    if not args.dry_run and (Path(__file__).parent / "PAUSED").exists():
        print(f"SKIP paused slot={args.slot} as-of={args.as_of}")
        return
    path: Path = args.image
    if not path.is_file():
        fail(f"image not found: {path}")
    size = path.stat().st_size
    if size <= 0:
        fail("empty image")
    if size > MAX_BYTES:
        fail(f"image too large: {size} bytes (max {MAX_BYTES})")

    stale = freshness_fail(args.as_of, path)
    if stale:
        if not args.dry_run:
            with receipt_lock():
                record(path, None, args.slot, args.as_of, "fail", reason=stale)
        fail(stale)

    # The lock covers the idempotency check, send, and every success/failure
    # receipt write. Concurrent runs therefore cannot both send one as-of/slot.
    with receipt_lock():
        receipt = load_receipt()
        prior = None if args.force else find_success(receipt, args.as_of, args.slot, path)
        if prior:
            print(f"SKIP already {prior['msg_id']} as-of={args.as_of} slot={args.slot}")
            return

        token, chat = load_secrets()
        caption = args.caption
        if caption is None and (args.as_of or args.slot):
            bits = [b for b in (args.slot, args.as_of) if b]
            caption = " · ".join(bits)

        if args.dry_run:
            print(
                f"DRY-RUN chat_id={chat} bytes={size} slot={args.slot} as-of={args.as_of}"
            )
            return

        retry = bool(args.force)
        try:
            mid = send_photo(token, chat, path, caption)
        except SystemExit:
            record(path, None, args.slot, args.as_of, "fail", retry=retry)
            raise
        except Exception as e:
            record(path, None, args.slot, args.as_of, "fail", reason=str(e), retry=retry)
            fail(f"{type(e).__name__}: {e}")
        record(path, mid, args.slot, args.as_of, "pushed", retry=retry)
        kind = "RETRY" if retry else "PUSHED"
        print(f"{kind} {mid}")


if __name__ == "__main__":
    main()
