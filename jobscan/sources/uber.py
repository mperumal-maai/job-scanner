"""Uber careers (jobs.uber.com) via the search API its job list uses: 10 postings a page,
newest first, with full descriptions."""
from __future__ import annotations

from .. import http
from ..models import Job
from ..textutil import html_to_text

SOURCE = "uber"
BASE = "https://jobs.uber.com"
MAX_JOBS = 1500


def parse_board(url: str) -> str | None:
    u = url or ""
    return "uber" if "jobs.uber.com" in u or "uber.com/us/en/careers" in u or "uber.com/careers" in u else None


def _page(page: int) -> dict:
    return http.get_json(f"{BASE}/api/jobs/search/", params={"page": page}) or {}


def _job(company: str, board: str, r: dict) -> Job:
    locs = r.get("Locations") or []
    names = [l.get("Address") or ", ".join(x for x in (l.get("City"), l.get("Region"), l.get("Country")) if x)
             for l in locs if isinstance(l, dict)]
    urls = r.get("Urls") or []
    path = next((u.get("Url") for u in urls if isinstance(u, dict) and u.get("IsDefault")), None) \
        or (urls[0].get("Url") if urls and isinstance(urls[0], dict) else f"/en/jobs/{r.get('Id')}/")
    job = Job(
        company=company, source=SOURCE, board=board, job_id=str(r.get("Id") or r.get("Reference")),
        title=(r.get("Title") or "").strip(), location="; ".join(n for n in names if n),
        url=BASE + path if path.startswith("/") else path, posted=r.get("DisplayDate") or "",
        description=html_to_text(r.get("Description") or ""),
    )
    if r.get("Remote"):
        job.remote = True
        job.workplace = "remote"
    countries = {(l.get("Country") or "") for l in locs if isinstance(l, dict)} - {""}
    if len(countries) == 1:
        job.extra["country"] = countries.pop()
    return job


def list_jobs(company: str, board: str, keywords=None) -> list[Job]:
    found: dict[str, Job] = {}
    page, pages = 1, None
    while len(found) < MAX_JOBS:
        data = _page(page)
        pages = int(data.get("totalPages") or 1) if pages is None else pages
        rows = data.get("jobs") or []
        for r in rows:
            job = _job(company, board, r)
            found.setdefault(job.job_id, job)
        if not rows or page >= pages:
            break
        page += 1
    return list(found.values())


def fetch_details(job: Job) -> None:
    """The search API already includes the full description."""


def count(board: str) -> int:
    return int(_page(1).get("totalJobs") or 0)
