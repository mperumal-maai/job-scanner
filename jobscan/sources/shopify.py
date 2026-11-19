"""Shopify careers (shopify.com/careers). The search page streams its data in React Router's
"turbo-stream" format; this reader decodes it to get the full role list."""
from __future__ import annotations

import json
import re

from .. import http
from ..models import Job
from . import _web

SOURCE = "shopify"
BASE = "https://www.shopify.com"
STREAM_RE = re.compile(r'streamController\.enqueue\(("(?:[^"\\]|\\.)*")\)', re.S)


def parse_board(url: str) -> str | None:
    return "shopify" if "shopify.com/careers" in (url or "") else None


def decode_turbo_stream(arr: list):
    """Rebuild the object graph from a flat turbo-stream array (values refer to other indexes)."""
    memo: dict[int, object] = {}

    def is_ref(v):
        return isinstance(v, int) and not isinstance(v, bool)

    def dec(i: int):
        if i < 0:
            return None
        if i in memo:
            return memo[i]
        v = arr[i]
        if isinstance(v, list):
            if v and isinstance(v[0], str) and len(v) <= 3 and re.fullmatch(r"[A-Z]", v[0]):
                out = v                       # special value (date, promise, ...); not needed here
            else:
                out = []
                memo[i] = out
                out.extend(dec(k) if is_ref(k) else k for k in v)
        elif isinstance(v, dict):
            out = {}
            memo[i] = out
            for k, val in v.items():
                name = arr[int(k[1:])] if k.startswith("_") and k[1:].isdigit() else k
                out[name] = dec(val) if is_ref(val) else val
        else:
            out = v
        memo[i] = out
        return out

    return dec(0)


def _roles(html: str) -> list[dict]:
    for m in STREAM_RE.finditer(html or ""):
        try:
            arr = json.loads(json.loads(m.group(1)))
        except ValueError:
            continue
        if not isinstance(arr, list) or not arr:
            continue
        root = decode_turbo_stream(arr)
        loader = (root or {}).get("loaderData") if isinstance(root, dict) else None
        for key, val in (loader or {}).items():
            if "careers" in key and isinstance(val, dict) and isinstance(val.get("roles"), list):
                return val["roles"]
    raise ValueError("Shopify careers page did not include the role list")


def list_jobs(company: str, board: str, keywords=None) -> list[Job]:
    _, html = http.get_page(f"{BASE}/careers/search")
    jobs = []
    for r in _roles(html):
        if not isinstance(r, dict) or not r.get("id"):
            continue
        locs = [l for l in r.get("locations") or [r.get("location")] if isinstance(l, str) and l]
        href = r.get("href") or ""
        job = Job(
            company=company, source=SOURCE, board=board, job_id=str(r["id"]),
            title=(r.get("title") or "").strip(), location="; ".join(locs),
            url=href if href.startswith("http") else BASE + href,
        )
        if any("remote" in l.lower() for l in locs):
            job.remote = True
        jobs.append(job)
    return jobs


def fetch_details(job: Job) -> None:
    _, html = http.get_page(job.url)
    page = _web.soup(html)
    body = page.select_one(".careers-role-copy") or page.select_one("main")
    job.description = _web.block_text(body)


def count(board: str) -> int:
    return len(list_jobs("", board))
