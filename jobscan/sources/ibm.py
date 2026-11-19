"""IBM careers via the search API behind ibm.com/careers/search (US postings, newest first).

IBM's job pages block automated readers, so only the short summary from search is available
for scoring; the dashboard link still opens the full posting.
"""
from __future__ import annotations

from .. import http
from ..models import Job
from ..textutil import html_to_text

SOURCE = "ibm"
API = "https://www-api.ibm.com/search/api/v2"
PAGE = 100
MAX_JOBS = 3000
FIELDS = ["_id", "title", "url", "description", "field_keyword_17", "field_keyword_19",
          "field_keyword_05", "field_text_01", "dcdate"]


def parse_board(url: str) -> str | None:
    u = url or ""
    return "us" if ("ibm.com/careers" in u or "careers.ibm.com" in u or "www-api.ibm.com/search" in u) else None


def _page(start: int) -> dict:
    body = {
        "appId": "careers", "scopes": ["careers2"], "query": {"bool": {"must": []}},
        "post_filter": {"bool": {"must": [{"term": {"field_keyword_05": "United States"}}]}},
        "size": PAGE, "from": start, "sort": [{"dcdate": "desc"}], "lang": "zz", "localeSelector": {},
        "sm": {"query": "", "lang": "zz"}, "_source": FIELDS,
    }
    return http.post_json(API, body) or {}


def _total(data: dict) -> int:
    t = (data.get("hits") or {}).get("total") or 0
    return int(t.get("value") if isinstance(t, dict) else t)


def list_jobs(company: str, board: str, keywords=None) -> list[Job]:
    found: dict[str, Job] = {}
    start, total = 0, None
    while start < MAX_JOBS:
        data = _page(start)
        total = _total(data) if total is None else total
        hits = (data.get("hits") or {}).get("hits") or []
        for h in hits:
            s = h.get("_source") or {}
            work = str(s.get("field_keyword_17") or "").lower()
            job = Job(
                company=company, source=SOURCE, board=board, job_id=str(s.get("field_text_01") or h.get("_id")),
                title=(s.get("title") or "").strip(), location=s.get("field_keyword_19") or "",
                url=s.get("url") or "", workplace=work, posted=s.get("dcdate") or "",
                description="(Only IBM's short search summary is available for this posting.)\n"
                            + html_to_text(s.get("description") or ""),
            )
            if "remote" in work:
                job.remote = True
            job.extra["country"] = s.get("field_keyword_05") or "United States"
            job.extra["short_description"] = True
            found.setdefault(job.job_id, job)
        start += PAGE
        if not hits or start >= total:
            break
    return list(found.values())


def fetch_details(job: Job) -> None:
    """Job pages are behind bot protection; keep the search summary."""


def count(board: str) -> int:
    return _total(_page(0))
