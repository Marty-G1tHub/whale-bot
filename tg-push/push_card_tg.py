#!/usr/bin/env python3
"""DEPRECATED: HTML Telegram pushes are disabled.

The Telegram delivery contract is image-only.  Do not use this command or
Telegram sendMessage; use /workspace/tg-push/push_photo_tg.py, the sole sendPhoto entry.
"""
from __future__ import annotations

import sys


def main() -> int:
    print(
        "FAIL push_card_tg.py is deprecated; HTML sendMessage is disabled. "
        "Use push_photo_tg.py (sendPhoto).",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
