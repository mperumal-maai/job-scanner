"""Oracle Recruiting Cloud (Candidate Experience) career sites, e.g. JPMorgan Chase and Dell.

Uses the same public REST endpoints the career site calls from the browser.
"""
from __future__ import annotations

import re
from urllib.parse import urlparse

from .. import http
from ..models import Job
from ..textutil import html_to_text

PAGE = 200                # the requisitions endpoint accepts up to 200 per page
MAX_JOBS = 8000           # JPMorgan Chase lists ~7,000; read newest-first
SITE_RE = re.compile(r"/sites/([A-Za-z0-9_]+)")
# Vanity career sites (careers.oracle.com, enterpriseplatform.dell.com) carry the real site number in
# the page, e.g. data-sitenumber="CX_45001". Some (careers.ti.com) call a separate *.oraclecloud.com host.
SITE_NUMBER_RE = re.compile(r"""(?:data-)?site-?number['"]?\s*[:=]\s*['"]?([A-Za-z0-9_]+)""", re.I)
CLOUD_HOST_RE = re.compile(r"([a-z0-9-]+\.fa(?:\.[a-z0-9-]+)?\.oraclecloud\.com)", re.I)
_site_cache: dict[str, tuple[str, str]] = {}


def parse_board(url: str) -> dict | None:
    if not url:
        return None
    u = urlparse(url if "://" in url else "https://" + url)
    m = SITE_RE.search(u.path)
    if "oraclecloud.com" not in u.netloc and not m:
        return None
    return {"host": u.netloc, "site": m.group(1) if m else "", "page": url}


def board_id(b: dict) -> str:
    return f"{b['host']}/{b.get('site', '')}"


def resolve(b: dict) -> tuple[str, str]:
    """Return (api_host, site_number) for a career site."""
    key = board_id(b)
    if key in _site_cache:
        return _site_cache[key]
    host, site = b["host"], b.get("site") or ""
    if "oraclecloud.com" in host and site:
        result = (host, site)
    else:
        page = b.get("page") or f"https://{host}/hcmUI/CandidateExperience/en/sites/{site}"
        final_url, html = http.get_page(page)
        m = SITE_NUMBER_RE.search(html)
        number = m.group(1) if m else (SITE_RE.search(urlparse(final_url).path) or [None, site])[1]
        if not number:
            raise ValueError(f"could not find the Oracle site number for {page}; use the /sites/... careers URL")
        cloud = CLOUD_HOST_RE.search(html)
        result = (cloud.group(1) if cloud else urlparse(final_url).netloc or host, number)
    _site_cache[key] = result
    return result


def resolve_site_number(b: dict) -> str:
    return resolve(b)[1]


def _search(api_host: str, site_number: str, offset: int, limit: int = PAGE) -> dict:
    finder = f"findReqs;siteNumber={site_number},limit={limit},offset={offset},sortBy=POSTING_DATES_DESC"
    return http.get_json(
        f"https://{api_host}/hcmRestApi/resources/latest/recruitingCEJobRequisitions",
        params={"onlyData": "true", "expand": "requisitionList.secondaryLocations", "finder": finder},
        timeout=45,
    )


def list_jobs(company: str, b: dict, keywords=None) -> list[Job]:
    """Read postings newest-first. Oracle's keyword search matches loosely ("program manager" returned
    mostly 'Consultant' roles at JPMorgan), so titles are filtered by the scanner instead."""
    api_host, site_number = resolve(b)
    found: dict[str, Job] = {}
    offset, total = 0, None
    while offset < MAX_JOBS:
        data = _search(api_host, site_number, offset)
        items = data.get("items") or []
        block = items[0] if items else {}
        if total is None:
            total = int(block.get("TotalJobsCount") or 0)
        reqs = block.get("requisitionList") or []
        for r in reqs:
            rid = str(r.get("Id"))
            locs = [r.get("PrimaryLocation") or ""]
            locs += [s.get("Name") or "" for s in (r.get("secondaryLocations") or [])]
            workplace = (r.get("WorkplaceType") or "").lower()
            job = Job(
                company=company, source="oracle", board=board_id(b), job_id=rid,
                title=(r.get("Title") or "").strip(),
                location="; ".join(dict.fromkeys(l for l in locs if l)),
                url=f"https://{b['host']}/hcmUI/CandidateExperience/en/sites/{b.get('site') or site_number}/job/{rid}",
                workplace=workplace, remote=True if "remote" in workplace else None,
                posted=r.get("PostedDate") or "",
                description=html_to_text(r.get("ShortDescriptionStr") or ""),
            )
            job.extra.update({"host": api_host, "site_number": site_number,
                              "country": r.get("PrimaryLocationCountry") or ""})
            found.setdefault(rid, job)
        offset += PAGE
        if not reqs or offset >= total:
            break
    return list(found.values())


def fetch_details(job: Job) -> None:
    finder = f'ById;Id="{job.job_id}",siteNumber={job.extra["site_number"]}'
    data = http.get_json(
        f"https://{job.extra['host']}/hcmRestApi/resources/latest/recruitingCEJobRequisitionDetails",
        params={"onlyData": "true", "expand": "all", "finder": finder},
    )
    items = data.get("items") or []
    if not items:
        return
    d = items[0]
    parts = [d.get("ExternalDescriptionStr"), d.get("ExternalResponsibilitiesStr"),
             d.get("ExternalQualificationsStr"), d.get("CorporateDescriptionStr")]
    job.description = "\n\n".join(html_to_text(p) for p in parts if p)


def count(b: dict) -> int:
    api_host, site_number = resolve(b)
    items = _search(api_host, site_number, 0, limit=1).get("items") or []
    return int((items[0] if items else {}).get("TotalJobsCount") or 0)
