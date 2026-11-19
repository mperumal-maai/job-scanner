"""SmartRecruiters public postings API: https://developers.smartrecruiters.com/docs/posting-api"""
from __future__ import annotations

import re

from .. import http
from ..models import Job
from ..textutil import html_to_text

API = "https://api.smartrecruiters.com/v1/companies"
URL_RE = re.compile(r"smartrecruiters\.com/(?:v1/companies/)?([A-Za-z0-9_-]+)")
PAGE = 100
MAX_JOBS = 6000   # AECOM lists 5,000+ postings
# Keyword search matches descriptions too (at ServiceNow "program manager" matched 572 of 820
# postings), so the whole board is read and the scanner filters titles itself.


def parse_board(url: str) -> str | None:
    m = URL_RE.search(url or "")
    return m.group(1) if m else None


def _to_job(company: str, board: str, p: dict) -> Job:
    loc = p.get("location") or {}
    parts = [loc.get("city"), loc.get("region"), (loc.get("country") or "").upper()]
    loc_text = loc.get("fullLocation") or ", ".join([x for x in parts if x])
    remote = loc.get("remote")
    workplace = "remote" if remote else ("hybrid" if loc.get("hybrid") else "")
    job = Job(
        company=company, source="smartrecruiters", board=board, job_id=str(p.get("id")),
        title=(p.get("name") or "").strip(), location=loc_text,
        url=f"https://jobs.smartrecruiters.com/{board}/{p.get('id')}",
        remote=bool(remote) if remote is not None else None, workplace=workplace,
        posted=p.get("releasedDate") or "",
    )
    job.extra["ref"] = p.get("ref") or f"{API}/{board}/postings/{p.get('id')}"
    job.extra["country"] = (loc.get("country") or "").upper()
    return job


def list_jobs(company: str, board: str, keywords=None) -> list[Job]:
    found: dict[str, Job] = {}
    offset, total = 0, None
    while offset < MAX_JOBS:
        data = http.get_json(f"{API}/{board}/postings", params={"limit": PAGE, "offset": offset})
        if total is None:
            total = int(data.get("totalFound") or 0)
        content = data.get("content") or []
        for p in content:
            job = _to_job(company, board, p)
            found.setdefault(job.job_id, job)
        offset += PAGE
        if not content or offset >= total:
            break
    return list(found.values())


def fetch_details(job: Job) -> None:
    data = http.get_json(job.extra.get("ref") or f"{API}/{job.board}/postings/{job.job_id}")
    sections = ((data.get("jobAd") or {}).get("sections") or {})
    parts = []
    for key in ("jobDescription", "qualifications", "additionalInformation"):
        sec = sections.get(key) or {}
        if sec.get("text"):
            parts.append(html_to_text(sec["text"]))
    job.description = "\n\n".join(parts)
    if data.get("applyUrl") and not job.url:
        job.url = data["applyUrl"]


def count(board: str) -> int:
    return int(http.get_json(f"{API}/{board}/postings", params={"limit": 1}).get("totalFound") or 0)
