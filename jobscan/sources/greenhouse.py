"""Greenhouse public job board API: https://developers.greenhouse.io/job-board.html"""
from __future__ import annotations

import re

from .. import http
from ..models import Job
from ..textutil import html_to_text

API = "https://boards-api.greenhouse.io/v1/boards"
URL_RE = re.compile(r"greenhouse\.io/(?:embed/job_board(?:/js)?\?for=|v1/boards/)?([A-Za-z0-9_-]+)")


def parse_board(url: str) -> str | None:
    m = URL_RE.search(url or "")
    return m.group(1) if m else None


def list_jobs(company: str, board: str, keywords=None) -> list[Job]:
    data = http.get_json(f"{API}/{board}/jobs")
    jobs = []
    for j in data.get("jobs", []):
        loc = (j.get("location") or {}).get("name", "") or ""
        offices = [o.get("name", "") for o in (j.get("offices") or []) if o.get("name")]
        extra = [o for o in offices if o.lower() not in loc.lower()]
        if extra:
            loc = "; ".join([loc] + extra) if loc else "; ".join(extra)
        jobs.append(Job(
            company=company, source="greenhouse", board=board, job_id=str(j.get("id")),
            title=(j.get("title") or "").strip(), location=loc,
            url=j.get("absolute_url") or f"https://job-boards.greenhouse.io/{board}/jobs/{j.get('id')}",
            posted=j.get("first_published") or j.get("updated_at") or "",
        ))
    return jobs


def fetch_details(job: Job) -> None:
    data = http.get_json(f"{API}/{job.board}/jobs/{job.job_id}", params={"pay_transparency": "true"})
    job.description = html_to_text(data.get("content", ""))
    ranges = data.get("pay_input_ranges") or []
    for r in ranges:
        if (r.get("currency_type") or "USD") != "USD":
            continue
        lo, hi = r.get("min_cents"), r.get("max_cents")
        if lo:
            job.pay_min = lo / 100
        if hi:
            job.pay_max = hi / 100
        job.pay_text = r.get("title") or ""
        break


def count(board: str) -> int:
    return len(http.get_json(f"{API}/{board}/jobs").get("jobs", []))


def board_name(board: str) -> str:
    return (http.get_json(f"{API}/{board}") or {}).get("name", "")
