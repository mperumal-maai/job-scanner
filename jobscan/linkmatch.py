"""Decide whether two posting links point at the same job. The dashboard uses the same rules
(in its page script), so a job Mike logs himself and the scanner's later find of it line up.

Two links are the same job when they match after cleanup (no tracking parameters, no locale
segment, no trailing slash), or when they share a job ID and the same site or company.
"""
from __future__ import annotations

import re
from urllib.parse import parse_qsl, unquote, urlparse

ID_PARAMS = {"gh_jid", "jobid", "job_id", "jid", "id", "pid", "jk", "reqid", "requisitionid", "positionid", "job"}
UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
# A job ID is a whole path segment (7001, R0047179, a UUID) or, inside a wordy slug, a long number
# or letter-prefixed number. Five-digit numbers inside slugs are skipped: they're often ZIP codes.
WHOLE_ID = re.compile(rf"^(?:{UUID}|[a-z]{{0,4}}-?\d{{4,}})$", re.I)
PART_ID = re.compile(rf"{UUID}|(?<![a-z0-9-])[a-z]{{1,4}}-?\d{{5,}}(?![a-z0-9])|\d{{6,}}", re.I)
LOCALE_SEG = re.compile(r"/(?:[a-z]{2}[-_][a-z]{2}|[a-z]{2})(?=/)")
# Hosts that serve many companies' boards: there a shared ID only counts within the same board.
SHARED_HOST = re.compile(r"(^|\.)(myworkdaysite\.com|greenhouse\.io|lever\.co|ashbyhq\.com|smartrecruiters\.com|"
                         r"rippling\.com|comeet\.com|comeet\.co|linkedin\.com|indeed\.com)$")


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower().replace("&", " and ")).strip()


def link_info(url: str) -> dict | None:
    url = (url or "").strip()
    if not url:
        return None
    u = urlparse(url if re.match(r"(?i)^https?:", url) else "https://" + url)
    if not u.netloc:
        return None
    host = u.netloc.lower().split(":")[0]
    host = host[4:] if host.startswith("www.") else host
    path = LOCALE_SEG.sub("", unquote(u.path).lower()).rstrip("/")
    q = {k.lower(): v.lower() for k, v in parse_qsl(u.query) if k.lower() in ID_PARAMS and v}
    qs = "&".join(f"{k}={q[k]}" for k in sorted(q))
    ids: set[str] = set()
    for seg in (s for s in path.split("/") if s):
        if WHOLE_ID.match(seg):
            ids.add(seg.replace("-", ""))
        else:
            ids.update(m.group(0).lower().replace("-", "") for m in PART_ID.finditer(re.sub(r"[_.]", " ", seg)))
    for v in q.values():
        if re.search(r"\d{4,}", v) or re.fullmatch(r"[0-9a-f-]{36}", v):
            ids.add(v.replace("-", ""))
    board = "/".join([s for s in path.split("/") if s][:2])
    return {"host": host, "path": path, "board": board, "canon": host + path + (f"?{qs}" if qs else ""), "ids": ids}


def same_company(a: str, b: str) -> bool:
    x, y = norm(a), norm(b)
    if not x or not y:
        return False
    return x == y or f" {x} " in f" {y} " or f" {y} " in f" {x} "


def same_job(company_a: str, link_a: str, company_b: str, link_b: str) -> bool:
    x, y = link_info(link_a), link_info(link_b)
    if not x or not y:
        return False
    if x["canon"] == y["canon"]:
        return True
    if not x["ids"] & y["ids"]:
        return False
    if same_company(company_a, company_b):
        return True
    if x["host"] != y["host"]:
        return False
    return not SHARED_HOST.search(x["host"]) or x["board"] == y["board"]
