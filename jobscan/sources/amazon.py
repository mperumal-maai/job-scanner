"""Amazon (amazon.jobs) via the search.json endpoint its search page uses.

Amazon lists tens of thousands of roles, so the reader runs two kinds of search:
  * every posting in New York (or the city in the URL's normalized_city_name[] parameter), and
  * US-wide searches for your kind of title (SEARCH_TERMS), newest first, so remote roles come in.
Amazon calls remote roles "virtual" and ties each to a state ("Virtual Location - Virginia"); those
states go in remote_places, and the location rule keeps a role only if one of them is home or
the whole US. Each posting lists all its locations, so a role based in Seattle and New York counts.
"""
from __future__ import annotations

from urllib.parse import parse_qs, urlparse

from .. import http
from ..models import Job, JobList
import json

from ..textutil import html_to_text
from ._web import REMOTE_TEXT, SEARCH_TERMS

SOURCE = "amazon"
API = "https://www.amazon.jobs/en/search.json"
PAGE = 100
CITY_CAP = 3000            # postings read from the city search
TERM_CAP = 3000            # newest postings read per nationwide title search (most finish well under)


def parse_board(url: str) -> str | None:
    if "amazon.jobs" not in (url or ""):
        return None
    q = parse_qs(urlparse(url).query)
    return (q.get("normalized_city_name[]") or q.get("normalized_city_name") or ["New York"])[0]


def board_id(city: str) -> str:
    return "us"


def _page(params: dict, offset: int) -> dict:
    return http.get_json(API, params={**params, "offset": offset, "result_limit": PAGE, "sort": "recent"}) or {}


def _places(r: dict) -> tuple[list[str], list[str]]:
    """(onsite locations, virtual places) from a posting's locations list."""
    onsite, virtual = [], []
    for item in r.get("locations") or []:
        if isinstance(item, str):
            try:
                item = json.loads(item)
            except ValueError:
                continue
        if not isinstance(item, dict):
            continue
        if str(item.get("type") or "").upper() == "VIRTUAL" or "virtual" in str(item.get("city") or "").lower():
            virtual.append(item.get("normalizedStateName") or item.get("normalizedCountryName") or "United States")
        else:
            onsite.append(item.get("normalizedLocation") or item.get("location") or "")
    if not onsite and not virtual:
        raw = r.get("location") or ""
        if "virtual" in raw.lower():
            virtual.append(r.get("state") or "United States")
        else:
            onsite.append(r.get("normalized_location") or raw)
    return [o for o in dict.fromkeys(onsite) if o], list(dict.fromkeys(virtual))


def _job(company: str, r: dict) -> Job:
    parts = [r.get("description") or "", "Basic qualifications", r.get("basic_qualifications") or "",
             "Preferred qualifications", r.get("preferred_qualifications") or ""]
    onsite, virtual = _places(r)
    loc = "; ".join(onsite + ([f"Virtual (remote): {', '.join(virtual)}"] if virtual else []))
    job = Job(
        company=company, source=SOURCE, board="us", job_id=str(r.get("id_icims") or r.get("id")),
        title=(r.get("title") or "").strip(), location=loc,
        url="https://www.amazon.jobs" + (r.get("job_path") or ""), posted=r.get("posted_date") or "",
        description=html_to_text("\n".join(parts)),
    )
    job.extra["country"] = r.get("country_code") or ""
    if virtual:
        job.remote = True
        job.workplace = "remote"
        job.extra["remote_places"] = virtual
    elif REMOTE_TEXT.search(job.description):
        job.remote = True
        job.workplace = "remote"
    return job


def _search(company: str, params: dict, cap: int, found: dict) -> bool:
    """Read one search into `found`. Returns True if it stopped at its cap."""
    offset, total = 0, None
    while offset < cap:
        data = _page(params, offset)
        total = int(data.get("hits") or 0) if total is None else total
        rows = data.get("jobs") or []
        for r in rows:
            job = _job(company, r)
            found.setdefault(job.job_id, job)
        offset += PAGE
        if not rows or offset >= total:
            return False
    return True


def list_jobs(company: str, city: str, keywords=None) -> list[Job]:
    found: dict[str, Job] = {}
    truncated = _search(company, {"normalized_city_name[]": city}, CITY_CAP, found)
    for term in keywords or SEARCH_TERMS:
        truncated |= _search(company, {"base_query": term, "normalized_country_code[]": "USA"}, TERM_CAP, found)
    return JobList(found.values(), truncated=truncated)


def fetch_details(job: Job) -> None:
    """search.json already includes the description and qualifications."""


def count(city: str) -> int:
    return int(_page({"normalized_city_name[]": city}, 0).get("hits") or 0)
