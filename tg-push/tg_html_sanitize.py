#!/usr/bin/env python3
"""TG HTML hygiene + card venue lines (Marty 2026-09-17)."""
from __future__ import annotations
import re
import html as H

# Card-face consensus venues only — never print failed venues (e.g. MEXC 不可用·403)
CARD_VENUES = ("OKX", "Bitget", "Gate", "Binance")


def venue_err_line(ex: str, err: str | None = None, code: int | None = None) -> str:
    """Sanitize error text if ever needed. Prefer omit_failed_venues on card face."""
    ex = (ex or "VENUE").strip() or "VENUE"
    if code is None and err:
        m = re.search(r"\b([45]\d\d)\b", str(err))
        if m:
            code = int(m.group(1))
    if code is not None:
        return f"{ex} 不可用·{code}"
    if err:
        s = re.sub(r"[<>]", "", str(err))
        s = re.sub(r"HTTPError\s*", "", s, flags=re.I).strip()
        s = re.sub(r"\s+", " ", s)
        return f"{ex} 不可用" + (f"·{s[:40]}" if s else "")
    return f"{ex} 不可用"


def format_card_venue_lines(venues: list[dict], *, show_failed: bool = False) -> list[str]:
    """Card face: only OKX/Bitget/Gate/Binance with ok=True.
    Failed venues (incl. MEXC backup fail) are omitted — Marty 2026-09-17.
    Consensus formula unchanged; MEXC may still be backup in desk logic.
    """
    by = {(v.get("ex") or ""): v for v in (venues or [])}
    lines = []
    for ex in CARD_VENUES:
        v = by.get(ex)
        if not v:
            continue
        if not v.get("ok"):
            if show_failed:
                err = str(v.get("error") or v.get("note") or "fail")
                m = re.search(r"\b([45]\d\d)\b", err)
                code = int(m.group(1)) if m else None
                lines.append(venue_err_line(ex, err, code))
            continue
        age = v.get("age_s")
        age_s = "—" if age is None else f"{age}s"
        mid = v.get("mid")
        last = v.get("last")
        mid_s = f"{float(mid):.2f}" if mid is not None else "—"
        last_s = f"{float(last):.2f}" if last is not None else "—"
        lines.append(f"{ex} mid {mid_s} · last {last_s} · 延迟{age_s}")
    return lines


def scrub_card_text(text: str) -> str:
    """Rewrite residual HTTPError / angle-bracket crumbs; drop bare MEXC fail lines."""
    def repl(m: re.Match) -> str:
        block = m.group(0)
        ex_m = re.match(r"([A-Za-z0-9]+)", block)
        ex = ex_m.group(1) if ex_m else "VENUE"
        code_m = re.search(r"\b([45]\d\d)\b", block)
        code = int(code_m.group(1)) if code_m else None
        return venue_err_line(ex, block, code)

    text = re.sub(r"[A-Za-z0-9]+[^\n]*HTTPError[^\n]*", repl, text, flags=re.I)
    text = re.sub(r"<[^>]*HTTPError[^>]*>", "", text, flags=re.I)
    text = re.sub(r"HTTPError", "不可用", text, flags=re.I)
    # Marty: strip card-face failed-venue lines (MEXC etc.)
    text = re.sub(
        r"(?m)^(?:MEXC|Bybit)\s*(?:不可用|FAIL|失败)[^\n]*\n?",
        "",
        text,
        flags=re.I,
    )
    return text


def escape_attr(s: str) -> str:
    return H.escape(s, quote=True)


if __name__ == "__main__":
    import sys
    sys.stdout.write(scrub_card_text(sys.stdin.read()))
