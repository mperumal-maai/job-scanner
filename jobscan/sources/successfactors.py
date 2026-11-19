"""SAP SuccessFactors Recruiting Marketing career sites (Altria).

Reads the site's own search service: POST {site}/services/recruiting/v1/jobs, 10 postings a page.
Needs "SuccessFactors" in the Hiring system column.
"""
from __future__ import annotations

from urllib.parse import urlparse

from .. import http
from ..models import Job
from . import _web

SOURCE = "successfactors"
MAX_JOBS = 2000


def parse_board(url: str) -> dict | None:
    if not url:
        return None
    u = urlparse(url if "://" in url else "https://" + url)
    return {"base": f"https://{u.netloc}"} if u.netloc else None


def board_id(b: dict) -> str:
    return urlparse(b["base"]).netloc


def _page(b: dict, page: int) -> dict:
    return http.post_json(f"{b['base']}/services/recruiting/v1/jobs", {
        "locale": "en_US", "pageNumber": page, "sortBy": "", "keywords": "", "location": "",
        "facetFilters": {}, "brand": "", "skills": [], "categoryId": 0, "alertId": "", "rcmCandidateId": "",
    }) or {}


def _first(v) -> str:
    if isinstance(v, list):
        return ", ".join(str(x) for x in v if x)
    return str(v or "")


def _job(company: str, b: dict, r: dict) -> Job:
    work = _first(r.get("cust_workModel")).lower()
    job = Job(
        company=company, source=SOURCE, board=board_id(b), job_id=str(r.get("id")),
        title=(r.get("unifiedStandardTitle") or "").strip(),
        location="; ".join(r.get("jobLocationShort") or []) if isinstance(r.get("jobLocationShort"), list)
        else str(r.get("jobLocationShort") or ""),
        url=f"{b['base']}/job/{r.get('unifiedUrlTitle')}/{r.get('id')}-en_US",
        workplace=work, posted=str(r.get("unifiedStandardStart") or ""),
    )
    if "remote" in work:
        job.remote = True
    job.extra["country"] = _first(r.get("jobLocationCountry"))
    return job


def list_jobs(company: str, b: dict, keywords=None) -> list[Job]:
    found: dict[str, Job] = {}
    page, total = 0, None
    while len(found) < MAX_JOBS:
        data = _page(b, page)
        total = int(data.get("totalJobs") or 0) if total is None else total
        rows = [x.get("response") or x for x in data.get("jobSearchResult") or []]
        new = 0
        for r in rows:
            job = _job(company, b, r)
            if job.job_id not in found:
                found[job.job_id] = job
                new += 1
        if not rows or not new or len(found) >= total:
            break
        page += 1
    return list(found.values())


def fetch_details(job: Job) -> None:
    _, html = http.get_page(job.url)
    page = _web.soup(html)
    desc = page.select_one("[itemprop='description']") or page.select_one(".jobdescription")
    if desc is not None:
        job.description = _web.block_text(desc)
    _web.apply_json_ld(job, html, keep_description=True)


def count(b: dict) -> int:
    return int(_page(b, 0).get("totalJobs") or 0)
