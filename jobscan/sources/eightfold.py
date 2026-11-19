"""Eightfold career sites (Netflix, Microsoft, Lockheed Martin, Micron, NetApp, Qualcomm).

Eightfold serves two public JSON APIs, depending on the site's version:
  * pcsx: /api/pcsx/search and /api/pcsx/position_details  (newer sites)
  * v2:   /api/apply/v2/jobs and /api/apply/v2/jobs/{id}    (older sites)
Both return 10 postings per page. The reader tries pcsx first and falls back to v2.
Sites on their own domain (explore.jobs.netflix.net) need "Eightfold" in the Hiring system column.
"""
from __future__ import annotations

import re
from urllib.parse import parse_qs, urlparse

from .. import http
from ..http import HttpError
from ..models import Job
from ..textutil import html_to_text

SOURCE = "eightfold"
PAGE = 10
MAX_JOBS = 1500           # newest postings read per site (Lockheed Martin lists ~7,000)
US = "United States"      # big sites are searched within the US only
DOMAIN_RE = re.compile(r'"domain"\s*:\s*"([a-z0-9.-]+\.[a-z]{2,})"', re.I)
_api_cache: dict[str, str] = {}


def parse_board(url: str) -> dict | None:
    if not url:
        return None
    u = urlparse(url if "://" in url else "https://" + url)
    if not u.netloc:
        return None
    domain = (parse_qs(u.query).get("domain") or [""])[0]
    return {"host": u.netloc, "domain": domain}


def board_id(b: dict) -> str:
    return b["host"]


def _locs(values) -> str:
    out = []
    for v in values or []:
        if isinstance(v, dict):
            v = v.get("name") or v.get("location") or ", ".join(str(x) for x in v.values() if isinstance(x, str))
        if v:
            out.append(str(v))
    return "; ".join(dict.fromkeys(out))


def _base(b: dict) -> str:
    return f"https://{b['host']}"


def _prepare(b: dict) -> str:
    """Load the careers page once: it sets the session cookies some sites (Microsoft) require,
    and it names the site's domain when the URL doesn't."""
    try:
        _, page = http.get_page(f"{_base(b)}/careers" + (f"?domain={b['domain']}" if b.get("domain") else ""))
    except Exception:
        page = ""
    if not b.get("domain"):
        m = DOMAIN_RE.search(page)
        if not m:
            raise ValueError(f"could not find the Eightfold domain for {b['host']}; add ?domain=… to the URL")
        b["domain"] = m.group(1)
    return b["domain"]


def _job(company: str, b: dict, api: str, p: dict) -> Job:
    if api == "pcsx":
        locs = p.get("standardizedLocations") or p.get("locations") or []
        url = p.get("positionUrl") or ""
        posted = p.get("postedTs")
        workplace = p.get("workLocationOption") or ""
    else:
        locs = p.get("locations") or ([p["location"]] if p.get("location") else [])
        url = p.get("canonicalPositionUrl") or ""
        posted = p.get("t_create")
        workplace = p.get("work_location_option") or ""
    if url and url.startswith("/"):
        url = _base(b) + url
    if not url:
        url = f"{_base(b)}/careers/job/{p.get('id')}"
    job = Job(
        company=company, source=SOURCE, board=board_id(b), job_id=str(p.get("id")),
        title=(p.get("name") or "").strip(), location=_locs(locs),
        url=url, workplace=str(workplace).lower().replace("_", " "),
        posted=str(posted or ""),
    )
    if "remote" in job.workplace:
        job.remote = True
    job.extra.update({"host": b["host"], "domain": b["domain"], "api": api})
    return job


def _search(b: dict, api: str, start: int, location: str) -> tuple[list, int]:
    if api == "pcsx":
        params = {"domain": b["domain"], "query": "", "start": start, "sort_by": "timestamp"}
        if location:
            params["location"] = location
        data = (http.get_json(f"{_base(b)}/api/pcsx/search", params=params) or {}).get("data") or {}
        return data.get("positions") or [], int(data.get("count") or 0)
    params = {"domain": b["domain"], "start": start, "num": PAGE, "sort_by": "timestamp"}
    data = http.get_json(f"{_base(b)}/api/apply/v2/jobs", params=params) or {}
    return data.get("positions") or [], int(data.get("count") or 0)


def _which_api(b: dict) -> str:
    key = b["host"]
    if key not in _api_cache:
        try:
            _search(b, "pcsx", 0, US)
            _api_cache[key] = "pcsx"
        except HttpError as exc:
            if exc.status not in (400, 403, 404, 405):
                raise
            _api_cache[key] = "v2"
    return _api_cache[key]


def list_jobs(company: str, b: dict, keywords=None) -> list[Job]:
    b = dict(b)
    _prepare(b)
    api = _which_api(b)
    location = US if api == "pcsx" else ""
    found: dict[str, Job] = {}
    start, total = 0, None
    while start < MAX_JOBS:
        positions, count = _search(b, api, start, location)
        total = count if total is None else total
        for p in positions:
            job = _job(company, b, api, p)
            found.setdefault(job.job_id, job)
        start += PAGE
        if not positions or start >= total:
            break
    return list(found.values())


def fetch_details(job: Job) -> None:
    base, domain = f"https://{job.extra['host']}", job.extra["domain"]
    if job.extra.get("api") == "pcsx":
        data = (http.get_json(f"{base}/api/pcsx/position_details",
                              params={"position_id": job.job_id, "domain": domain, "hl": "en"}) or {}).get("data") or {}
        desc = data.get("jobDescription") or ""
        locs = data.get("standardizedLocations") or data.get("locations") or []
        workplace = data.get("workLocationOption") or ""
    else:
        data = http.get_json(f"{base}/api/apply/v2/jobs/{job.job_id}", params={"domain": domain}) or {}
        desc = data.get("job_description") or ""
        locs = data.get("locations") or []
        workplace = data.get("work_location_option") or ""
    job.description = html_to_text(desc)
    custom = [(k[len("efcustomText"):], v) for k, v in data.items()
              if k.startswith("efcustomText") and isinstance(v, (str, int, float)) and str(v).strip()]
    if custom:   # site-specific fields such as pay range, clearance and telework location
        job.description += "\n\n" + "\n".join(f"{k}: {html_to_text(str(v))}" for k, v in custom)
    if locs:
        job.location = _locs(locs)
    if workplace:
        job.workplace = str(workplace).lower().replace("_", " ")
        if "remote" in job.workplace:
            job.remote = True


def count(b: dict) -> int:
    b = dict(b)
    _prepare(b)
    api = _which_api(b)
    return _search(b, api, 0, US if api == "pcsx" else "")[1]
