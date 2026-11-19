"""Rippling ATS job boards (Rippling, Reserv): https://ats.rippling.com/{board}/jobs"""
from __future__ import annotations

import re

from .. import http
from ..models import Job
from ..textutil import html_to_text

SOURCE = "rippling"
API = "https://api.rippling.com/platform/api/ats/v1/board"
URL_RE = re.compile(r"ats\.rippling\.com/(?:[a-z]{2}-[A-Z]{2}/)?([A-Za-z0-9_-]+)")


def parse_board(url: str) -> str | None:
    m = URL_RE.search(url or "")
    return m.group(1) if m else None


def list_jobs(company: str, board: str, keywords=None) -> list[Job]:
    data = http.get_json(f"{API}/{board}/jobs") or []
    rows = data if isinstance(data, list) else data.get("items") or data.get("jobs") or []
    jobs = []
    for r in rows:
        loc = (r.get("workLocation") or {}).get("label") or ""
        job = Job(
            company=company, source=SOURCE, board=board, job_id=str(r.get("uuid") or r.get("id")),
            title=(r.get("name") or "").strip(), location=loc,
            url=r.get("url") or f"https://ats.rippling.com/{board}/jobs/{r.get('uuid')}",
        )
        if "remote" in loc.lower():
            job.remote = True
        jobs.append(job)
    return jobs


def _description(d) -> str:
    if isinstance(d, str):
        return html_to_text(d)
    if isinstance(d, dict):
        return "\n\n".join(html_to_text(v) for v in d.values() if isinstance(v, str) and v)
    return ""


def fetch_details(job: Job) -> None:
    d = http.get_json(f"{API}/{job.board}/jobs/{job.job_id}") or {}
    job.description = _description(d.get("description"))
    locs = [(l or {}).get("label") or (l or {}).get("name") or "" for l in d.get("workLocations") or []
            if isinstance(l, dict)] or [l for l in d.get("workLocations") or [] if isinstance(l, str)]
    if locs:
        job.location = "; ".join(dict.fromkeys(l for l in locs if l))
        if "remote" in job.location.lower():
            job.remote = True
    job.posted = str(d.get("createdOn") or job.posted)


def count(board: str) -> int:
    data = http.get_json(f"{API}/{board}/jobs") or []
    return len(data if isinstance(data, list) else data.get("items") or data.get("jobs") or [])
