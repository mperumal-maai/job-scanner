"""Radancy (TalentBrew) career sites: Disney, Intuit, ICON, Arm.

These sites load search results as an HTML fragment from {site}/search-jobs/results.
Detected from a URL ending in /search-jobs, or "Radancy" in the Hiring system column.
"""
from __future__ import annotations

import re
from urllib.parse import urlparse

from .. import http
from ..models import Job
from . import _web

SOURCE = "radancy"
PER_PAGE = 100
MAX_JOBS = 3000
PAGES_RE = re.compile(r'data-total-pages="(\d+)"')
TOTAL_RE = re.compile(r'data-total-results="(\d+)"')
XHR = {"X-Requested-With": "XMLHttpRequest", "Accept": "application/json, text/javascript, */*; q=0.01"}


def parse_board(url: str) -> dict | None:
    if not url:
        return None
    u = urlparse(url if "://" in url else "https://" + url)
    if not u.netloc:
        return None
    path = u.path.rstrip("/")
    prefix = path[: path.find("/search-jobs")] if "/search-jobs" in path else path
    return {"base": f"https://{u.netloc}", "prefix": prefix}


def board_id(b: dict) -> str:
    return urlparse(b["base"]).netloc + b["prefix"]


def _params(page: int) -> dict:
    return {
        "ActiveFacetID": 0, "CurrentPage": page, "RecordsPerPage": PER_PAGE, "Distance": 50,
        "RadiusUnitType": 0, "Keywords": "", "Location": "", "ShowRadius": "False",
        "IsPagination": "False" if page == 1 else "True", "CustomFacetName": "", "FacetTerm": "",
        "FacetType": 0, "SearchResultsModuleName": "Search Results", "SearchFiltersModuleName": "Search Filters",
        "SortCriteria": 0, "SortDirection": 0, "SearchType": 5, "PostalCode": "", "fc": "", "fl": "",
        "fcf": "", "afc": "", "afl": "", "afcf": "",
    }


def _page(b: dict, page: int) -> tuple[str, int]:
    data = http.get_json(f"{b['base']}{b['prefix']}/search-jobs/results", params=_params(page), headers=XHR)
    html = (data or {}).get("results") or ""
    m = PAGES_RE.search(html)
    return html, int(m.group(1)) if m else 1


def _parse(company: str, b: dict, html: str) -> list[Job]:
    jobs = []
    for a in _web.soup(html).select("a[data-job-id]"):
        href = a.get("href") or ""
        if "/job/" not in href:
            continue
        title_el = a.find(["h2", "h3"])
        loc_el = a.select_one(".job-location")
        date_el = a.select_one(".job-date-posted")
        job = Job(
            company=company, source=SOURCE, board=board_id(b), job_id=str(a["data-job-id"]),
            title=_web.text(title_el) or _web.text(a), location=_web.text(loc_el),
            url=href if href.startswith("http") else b["base"] + href, posted=_web.text(date_el),
        )
        if "remote" in job.location.lower():
            job.remote = True
        jobs.append(job)
    return jobs


def list_jobs(company: str, b: dict, keywords=None) -> list[Job]:
    found: dict[str, Job] = {}
    page, pages = 1, 1
    while page <= pages and len(found) < MAX_JOBS:
        html, pages = _page(b, page)
        batch = _parse(company, b, html)
        for j in batch:
            found.setdefault(j.job_id, j)
        if not batch:
            break
        page += 1
    return list(found.values())[:MAX_JOBS]


def fetch_details(job: Job) -> None:
    _, html = http.get_page(job.url)
    page = _web.soup(html)
    desc = page.select_one(".ats-description") or page.select_one("[class*='job-description']")
    if desc is not None:
        job.description = _web.block_text(desc)
    _web.apply_json_ld(job, html, keep_description=True)


def count(b: dict) -> int:
    html, pages = _page(b, 1)
    m = TOTAL_RE.search(html)
    return int(m.group(1)) if m else len(_parse("", b, html))
