"""Comeet job boards (Cyera): https://www.comeet.com/jobs/{company}/{uid}

The board page embeds every open position, with descriptions, as COMPANY_POSITIONS_DATA.
"""
from __future__ import annotations

import json
import re

from .. import http
from ..models import Job
from ..textutil import html_to_text

SOURCE = "comeet"
URL_RE = re.compile(r"comeet\.(?:co|com)/jobs/([A-Za-z0-9_.-]+/[A-Za-z0-9_.]+)")
DATA_RE = re.compile(r"COMPANY_POSITIONS_DATA\s*=\s*")


def parse_board(url: str) -> str | None:
    m = URL_RE.search(url or "")
    return m.group(1) if m else None


def _positions(board: str) -> list[dict]:
    _, html = http.get_page(f"https://www.comeet.com/jobs/{board}")
    m = DATA_RE.search(html)
    if not m:
        raise ValueError("Comeet page did not include COMPANY_POSITIONS_DATA")
    data, _ = json.JSONDecoder().raw_decode(html, m.end())
    return data if isinstance(data, list) else []


def list_jobs(company: str, board: str, keywords=None) -> list[Job]:
    jobs = []
    for p in _positions(board):
        loc = p.get("location") or {}
        name = ", ".join(dict.fromkeys(x for x in (loc.get("city"), loc.get("state"), loc.get("name")) if x))
        workplace = str(p.get("workplace_type") or "").lower()
        details = (p.get("custom_fields") or {}).get("details") or []
        desc = "\n\n".join(f"{d.get('name', '')}\n{html_to_text(d.get('value') or '')}" for d in details
                           if isinstance(d, dict) and d.get("value"))
        job = Job(
            company=company, source=SOURCE, board=board, job_id=str(p.get("uid")),
            title=(p.get("name") or "").strip(), location=name,
            url=p.get("url_comeet_hosted_page") or p.get("url_active_page") or "",
            workplace=workplace, posted=str(p.get("time_updated") or ""), description=desc,
        )
        if loc.get("is_remote") or "remote" in workplace:
            job.remote = True
        job.extra["country"] = loc.get("country") or ""
        jobs.append(job)
    return jobs


def fetch_details(job: Job) -> None:
    """The board page already includes the full description."""


def count(board: str) -> int:
    return len(_positions(board))
