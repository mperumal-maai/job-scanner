from __future__ import annotations

import html
import re

_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"[ \t\r\f\v]+")
_NL = re.compile(r"\n\s*\n+")


def html_to_text(raw: str) -> str:
    """Turn job-description HTML (sometimes HTML-escaped twice) into plain text."""
    if not raw:
        return ""
    text = html.unescape(raw)
    if "&lt;" in text or "&amp;" in text:
        text = html.unescape(text)
    text = re.sub(r"(?i)<\s*br\s*/?>", "\n", text)
    text = re.sub(r"(?i)</\s*(p|div|li|h\d|tr)\s*>", "\n", text)
    text = re.sub(r"(?i)<\s*li[^>]*>", "\n- ", text)
    text = _TAG.sub(" ", text)
    text = _WS.sub(" ", text)
    text = _NL.sub("\n\n", text)
    return text.strip()


_MONEY = re.compile(
    r"\$\s?(\d{2,3}(?:,\d{3})+|\d{2,3}(?:\.\d+)?\s?[kK]|\d{4,7})(?:\.\d{2})?"
)


def _money_value(token: str) -> float | None:
    t = token.replace(",", "").replace(" ", "")
    try:
        if t.lower().endswith("k"):
            return float(t[:-1]) * 1000
        return float(t)
    except ValueError:
        return None


def find_salary_range(text: str) -> tuple[float | None, float | None]:
    """Best-effort annual USD range from free text like '$150,000 - $210,000'.

    Ignores hourly-looking amounts (< $1,000) and returns (None, None) when nothing
    plausible is found.
    """
    if not text:
        return None, None
    values = [_money_value(m.group(1)) for m in _MONEY.finditer(text)]
    values = [v for v in values if v and 30_000 <= v <= 2_000_000]
    if not values:
        return None, None
    # Pay ranges are usually written as the first pair of amounts.
    pair = values[:2]
    return min(pair), max(pair)


def truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0] + " ..."
