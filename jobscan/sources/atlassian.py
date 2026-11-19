"""Atlassian careers: one JSON list (with full descriptions) behind atlassian.com/company/careers."""
from __future__ import annotations

from .. import http
from ..models import Job
from ..textutil import html_to_text

SOURCE = "atlassian"
API = "https://www.atlassian.com/endpoint/careers/listings"


def parse_board(url: str) -> str | None:
    return "atlassian" if "atlassian.com/company/careers" in (url or "") or API in (url or "") else None


def list_jobs(company: str, board: str, keywords=None) -> list[Job]:
    jobs = []
    for r in http.get_json(API) or []:
        locs = [l for l in r.get("locations") or [] if l]
        desc = "\n\n".join(html_to_text(r.get(k) or "") for k in ("overview", "responsibilities", "qualifications"))
        post = r.get("portalJobPost") or {}
        job = Job(
            company=company, source=SOURCE, board=board, job_id=str(r.get("id")),
            title=(r.get("title") or "").strip(), location="; ".join(locs),
            url=f"https://www.atlassian.com/company/careers/details/{r.get('id')}",
            posted=post.get("updatedDate") or "", description=desc.strip(),
        )
        if any("remote" in l.lower() for l in locs):
            job.remote = True
        jobs.append(job)
    return jobs


def fetch_details(job: Job) -> None:
    """The list already includes the full description."""


def count(board: str) -> int:
    return len(http.get_json(API) or [])
