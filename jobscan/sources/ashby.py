"""Ashby public job posting API: https://developers.ashbyhq.com/docs/public-job-posting-api"""
from __future__ import annotations

import re
from urllib.parse import quote

from .. import http
from ..models import Job

API = "https://api.ashbyhq.com/posting-api/job-board"
URL_RE = re.compile(r"ashbyhq\.com/(?:posting-api/job-board/)?([A-Za-z0-9_.%-]+)")


def parse_board(url: str) -> str | None:
    m = URL_RE.search(url or "")
    return m.group(1) if m else None


def _salary(job: Job, comp: dict | None) -> None:
    if not comp:
        return
    for c in comp.get("summaryComponents") or []:
        if (c.get("compensationType") or "").lower() != "salary":
            continue
        if (c.get("currencyCode") or "USD") != "USD":
            continue
        interval = (c.get("interval") or "").lower()
        mult = 2080 if "hour" in interval else (12 if "month" in interval else 1)
        if c.get("minValue"):
            job.pay_min = float(c["minValue"]) * mult
        if c.get("maxValue"):
            job.pay_max = float(c["maxValue"]) * mult
        break
    job.pay_text = comp.get("compensationTierSummary") or comp.get("scrapeableCompensationSalarySummary") or ""


def list_jobs(company: str, board: str, keywords=None) -> list[Job]:
    data = http.get_json(f"{API}/{quote(board, safe='.')}", params={"includeCompensation": "true"})
    jobs = []
    for p in data.get("jobs", []) or []:
        if p.get("isListed") is False:
            continue
        locs = [p.get("location") or ""]
        for s in p.get("secondaryLocations") or []:
            locs.append(s.get("location") or "")
        addr = ((p.get("address") or {}).get("postalAddress") or {})
        country = addr.get("addressCountry") or ""
        loc = "; ".join(dict.fromkeys([l for l in locs if l]))
        if not loc and country:
            loc = country
        workplace = (p.get("workplaceType") or "").lower()
        job = Job(
            company=company, source="ashby", board=board, job_id=str(p.get("id")),
            title=(p.get("title") or "").strip(), location=loc, url=p.get("jobUrl") or "",
            remote=bool(p.get("isRemote")) if p.get("isRemote") is not None else None,
            workplace=workplace, posted=p.get("publishedAt") or "",
            description=p.get("descriptionPlain") or "",
        )
        job.extra["country"] = country
        _salary(job, p.get("compensation"))
        jobs.append(job)
    return jobs


def fetch_details(job: Job) -> None:
    """Ashby returns full descriptions in the list call; nothing to do."""


def count(board: str) -> int:
    return len(http.get_json(f"{API}/{quote(board, safe='.')}").get("jobs", []) or [])
