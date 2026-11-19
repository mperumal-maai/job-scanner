"""Apple (jobs.apple.com). Search pages carry their results as server-rendered hydration data.

Two searches: every posting in New York City (or the location in the URL's ?location= parameter),
and every US "Home Office" (remote) posting. Apple ties each home-office role to a metro area, which
goes in remote_places; the location rule keeps a role only if that area is home or the whole US.
"""
from __future__ import annotations

import json
import re
from urllib.parse import parse_qs, quote, urlparse

from .. import http
from ..models import Job, JobList
from ..textutil import html_to_text

SOURCE = "apple"
BASE = "https://jobs.apple.com/en-us"
PAGE = 20
CITY_CAP = 1500            # postings read from the city search
HOME_PAGES = 25            # pages (20 postings each) read from the US home-office search (~40 today)
US = "united-states-USA"
HYDRATION_RE = re.compile(r'__staticRouterHydrationData\s*=\s*JSON\.parse\(("(?:[^"\\]|\\.)*")\)', re.S)


def parse_board(url: str) -> str | None:
    if "jobs.apple.com" not in (url or ""):
        return None
    return (parse_qs(urlparse(url).query).get("location") or ["new-york-city-NYC"])[0]


def hydration(html: str) -> dict:
    m = HYDRATION_RE.search(html or "")
    if not m:
        raise ValueError("Apple page did not include hydration data")
    literal = re.sub(r"\\x([0-9a-fA-F]{2})", r"\\u00\1", m.group(1))
    return json.loads(json.loads(literal))


def _find(obj, key: str):
    """The first dict value stored under `key`, or the dict that holds `key` when key == "searchResults"."""
    if isinstance(obj, dict):
        if key in obj:
            return obj if key == "searchResults" else obj[key]
        for v in obj.values():
            r = _find(v, key)
            if r is not None:
                return r
    elif isinstance(obj, list):
        for v in obj:
            r = _find(v, key)
            if r is not None:
                return r
    return None


def board_id(location: str) -> str:
    return "us"


def _page(location: str, page: int, home_office: bool = False) -> tuple[list, int]:
    url = f"{BASE}/search?location={quote(location)}&page={page}"
    if home_office:
        url += "&homeOffice=true"
    _, html = http.get_page(url)
    search = _find(hydration(html), "searchResults") or {}
    return search.get("searchResults") or [], int(search.get("totalRecords") or 0)


def _loc(locations) -> tuple[str, str]:
    names, country = [], ""
    for l in locations or []:
        if isinstance(l, dict):
            names.append(", ".join(x for x in (l.get("name"), l.get("countryName")) if x))
            country = country or l.get("countryName") or l.get("countryID") or ""
        elif l:
            names.append(str(l))
    return "; ".join(n for n in names if n), country


def _job(company: str, r: dict) -> Job:
    pid = str(r.get("positionId") or r.get("id"))
    slug = r.get("transformedPostingTitle") or ""
    loc, country = _loc(r.get("locations"))
    job = Job(
        company=company, source=SOURCE, board="us", job_id=pid,
        title=(r.get("postingTitle") or "").strip(), location=loc,
        url=f"{BASE}/details/{pid}/{slug}", posted=r.get("postDateInGMT") or r.get("postingDate") or "",
        description=html_to_text(r.get("jobSummary") or ""),
    )
    if r.get("homeOffice"):
        job.remote = True
        job.workplace = "remote"
        names = [l.get("name") for l in r.get("locations") or [] if isinstance(l, dict) and l.get("name")]
        job.extra["remote_places"] = names or ["United States"]
    job.extra.update({"country": country, "slug": slug})
    return job


def _search(company: str, location: str, home_office: bool, max_pages: int, found: dict) -> bool:
    """Read one search into `found`. Returns True if it stopped at its cap."""
    total = None
    for page in range(1, max_pages + 1):
        rows, n = _page(location, page, home_office)
        total = n if total is None else total
        for r in rows:
            job = _job(company, r)
            found.setdefault(job.job_id, job)       # the city search runs first, so its row wins
        if not rows or page * PAGE >= total:
            return False
    return True


def list_jobs(company: str, location: str, keywords=None) -> list[Job]:
    found: dict[str, Job] = {}
    truncated = _search(company, location, False, CITY_CAP // PAGE, found)
    truncated |= _search(company, US, True, HOME_PAGES, found)
    return JobList(found.values(), truncated=truncated)


def fetch_details(job: Job) -> None:
    _, html = http.get_page(job.url)
    jd = _find(hydration(html), "jobsData") or {}
    if isinstance(jd, list):
        jd = jd[0] if jd else {}
    parts = []
    for key, label in (("jobSummary", "Summary"), ("description", "Description"),
                       ("minimumQualifications", "Minimum qualifications"),
                       ("preferredQualifications", "Preferred qualifications"),
                       ("responsibilities", "Responsibilities"), ("payAndBenefits", "Pay and benefits")):
        v = jd.get(key)
        if isinstance(v, list):
            v = "\n".join(str(x) for x in v)
        if v:
            parts.append(f"{label}\n{html_to_text(str(v))}")
    if parts:
        job.description = "\n\n".join(parts)


def count(location: str) -> int:
    return _page(location, 1)[1]
