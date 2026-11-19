"""Lever postings API: https://github.com/lever/postings-api"""
from __future__ import annotations

import re

from .. import http
from ..models import Job
from ..textutil import html_to_text

API = "https://api.lever.co/v0/postings"
URL_RE = re.compile(r"lever\.co/(?:v0/postings/)?([A-Za-z0-9_.-]+)")


def parse_board(url: str) -> str | None:
    m = URL_RE.search(url or "")
    return m.group(1) if m else None


def _salary(job: Job, sr: dict | None) -> None:
    if not sr or (sr.get("currency") or "USD") != "USD":
        return
    interval = (sr.get("interval") or "").lower()
    mult = 1
    if "hour" in interval:
        mult = 2080
    elif "month" in interval:
        mult = 12
    if sr.get("min"):
        job.pay_min = float(sr["min"]) * mult
    if sr.get("max"):
        job.pay_max = float(sr["max"]) * mult


def list_jobs(company: str, board: str, keywords=None) -> list[Job]:
    data = http.get_json(f"{API}/{board}", params={"mode": "json"})
    jobs = []
    for p in data if isinstance(data, list) else []:
        cats = p.get("categories") or {}
        locs = [cats.get("location") or ""] + list(cats.get("allLocations") or [])
        loc = "; ".join(dict.fromkeys([l for l in locs if l]))
        desc = "\n\n".join(filter(None, [
            p.get("descriptionPlain") or "",
            "\n\n".join(f"{l.get('text','')}\n{html_to_text(l.get('content',''))}" for l in (p.get("lists") or [])),
            p.get("additionalPlain") or "",
        ]))
        workplace = (p.get("workplaceType") or "").lower()
        job = Job(
            company=company, source="lever", board=board, job_id=str(p.get("id")),
            title=(p.get("text") or "").strip(), location=loc, url=p.get("hostedUrl") or "",
            workplace=workplace, remote=True if workplace == "remote" else None,
            posted=str(p.get("createdAt") or ""), description=desc,
        )
        job.extra["country"] = p.get("country") or ""
        _salary(job, p.get("salaryRange"))
        jobs.append(job)
    return jobs


def fetch_details(job: Job) -> None:
    """Lever returns full descriptions in the list call; nothing to do."""


def count(board: str) -> int:
    data = http.get_json(f"{API}/{board}", params={"mode": "json"})
    return len(data) if isinstance(data, list) else 0
