"""Jibe (iCIMS Attract) career sites: Costco, AMD, DocuSign.

The site's own /api/jobs endpoint returns postings newest-first with full descriptions.
Needs "Jibe" (or "iCIMS Jibe") in the Hiring system column, since the sites live on company domains.
"""
from __future__ import annotations

from urllib.parse import urlparse

from .. import http
from ..models import Job
from ..textutil import html_to_text

SOURCE = "jibe"
PAGE = 100
MAX_JOBS = 2000           # Costco lists ~19,000 (mostly warehouse roles); read newest-first


def parse_board(url: str) -> dict | None:
    if not url:
        return None
    u = urlparse(url if "://" in url else "https://" + url)
    if not u.netloc:
        return None
    path = u.path.rstrip("/")
    if not path.endswith("/jobs"):
        path = path + "/jobs" if path else "/jobs"
    return {"base": f"https://{u.netloc}", "jobs_path": path}


def board_id(b: dict) -> str:
    return urlparse(b["base"]).netloc


def _page(b: dict, page: int) -> dict:
    return http.get_json(f"{b['base']}/api/jobs", params={
        "page": page, "limit": PAGE, "sortBy": "posted_date", "descending": "true", "internal": "false",
    }) or {}


def _job(company: str, b: dict, d: dict) -> Job:
    loc = d.get("full_location") or ", ".join(x for x in (d.get("city"), d.get("state"), d.get("country")) if x)
    slug = d.get("slug") or d.get("req_id") or ""
    loc_type = str(d.get("location_type") or "").lower()
    if not any(w in loc_type for w in ("remote", "hybrid", "onsite", "on-site", "office")):
        loc_type = ""                         # e.g. "LAT_LNG" just says how the location is stored
    desc = "\n\n".join(str(d.get(k) or "") for k in ("description", "responsibilities", "qualifications"))
    job = Job(
        company=company, source=SOURCE, board=board_id(b), job_id=str(d.get("req_id") or slug),
        title=(d.get("title") or "").strip(), location=loc,
        url=f"{b['base']}{b['jobs_path']}/{slug}" if slug else (d.get("apply_url") or ""),
        workplace=loc_type, posted=str(d.get("posted_date") or ""),
        description=html_to_text(desc),
    )
    for attr, key in (("pay_min", "salary_min_value"), ("pay_max", "salary_max_value")):
        try:
            if d.get(key):
                v = float(d[key])
                setattr(job, attr, v * 2080 if v < 1000 else v)     # hourly rates become yearly
        except (TypeError, ValueError):
            pass
    if "remote" in loc_type or "remote" in loc.lower():
        job.remote = True
    job.extra["country"] = d.get("country_code") or d.get("country") or ""
    return job


def list_jobs(company: str, b: dict, keywords=None) -> list[Job]:
    found: dict[str, Job] = {}
    page, total = 1, None
    while len(found) < MAX_JOBS:
        data = _page(b, page)
        total = int(data.get("totalCount") or 0) if total is None else total
        rows = data.get("jobs") or []
        for r in rows:
            job = _job(company, b, r.get("data") or r)
            found.setdefault(job.job_id, job)
        if not rows or page * PAGE >= total:
            break
        page += 1
    return list(found.values())[:MAX_JOBS]


def fetch_details(job: Job) -> None:
    """The list call already includes the full description."""


def count(b: dict) -> int:
    return int(_page(b, 1).get("totalCount") or 0)
