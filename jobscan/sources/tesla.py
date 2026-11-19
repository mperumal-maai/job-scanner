"""Tesla careers (tesla.com/careers): one JSON list of every posting plus a detail endpoint.

Tesla's site uses strong bot protection; if it refuses the scanner, the Scan log shows an HTTP error
for Tesla and the other companies are unaffected.
"""
from __future__ import annotations

from .. import http
from ..models import Job
from ..textutil import html_to_text
from ._web import slugify

SOURCE = "tesla"
BASE = "https://www.tesla.com"
HEADERS = {"Accept": "application/json", "Referer": "https://www.tesla.com/careers/search/"}


def parse_board(url: str) -> str | None:
    return "tesla" if "tesla.com/careers" in (url or "") or "tesla.com/cua-api" in (url or "") else None


def _state() -> dict:
    return http.get_json(f"{BASE}/cua-api/apps/careers/state", headers=HEADERS) or {}


def list_jobs(company: str, board: str, keywords=None) -> list[Job]:
    data = _state()
    lookup = data.get("lookup") or {}
    places = lookup.get("locations") or {}
    jobs = []
    for r in data.get("listings") or []:
        title = (r.get("t") or "").strip()
        loc = places.get(str(r.get("l"))) or ""
        jobs.append(Job(
            company=company, source=SOURCE, board=board, job_id=str(r.get("id")), title=title,
            location=loc if isinstance(loc, str) else str(loc),
            url=f"{BASE}/careers/search/job/{slugify(title)}-{r.get('id')}",
        ))
    return jobs


def fetch_details(job: Job) -> None:
    d = http.get_json(f"{BASE}/cua-api/careers/job/{job.job_id}", headers=HEADERS) or {}
    parts = [d.get(k) or "" for k in ("jobDescription", "jobResponsibilities", "jobRequirements",
                                      "jobCompensationAndBenefits")]
    job.description = html_to_text("\n".join(p for p in parts if p))
    if d.get("location"):
        job.location = d["location"]
    job.extra["country"] = d.get("country") or ""
    if d.get("url"):
        job.url = d["url"] if d["url"].startswith("http") else BASE + d["url"]


def count(board: str) -> int:
    return len(_state().get("listings") or [])
