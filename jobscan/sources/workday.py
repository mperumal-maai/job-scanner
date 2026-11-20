"""Workday career sites (myworkdayjobs.com) via the public CXS endpoints the sites themselves use."""
from __future__ import annotations

import re
from urllib.parse import parse_qs, urlparse

from .. import http
from ..models import Job
from ..textutil import html_to_text

PAGE = 20                 # Workday rejects larger pages
MAX_JOBS = 2000           # newest postings read per site; huge employers (retail, hospitals) are capped
# Workday's keyword search matches descriptions as well as titles (at Visa, "program manager" matched
# 554 of 888 postings), so the scanner reads the whole board newest-first and filters titles itself.
LOCALE = re.compile(r"^[a-z]{2}-[A-Z]{2}$")
# After the first run, stop paging once postings are older than this many days. Workday limits how
# often one machine may ask across all its companies, and reading 2,000 postings at a big employer
# every day (100 requests each) is what used it up. None = read the whole board (first run, feeds).
RECENT_DAYS: int | None = None
_AGE = re.compile(r"(\d+)\+?\s*day", re.I)


def _age_days(posted: str) -> int:
    t = (posted or "").lower()
    if "today" in t:
        return 0
    if "yesterday" in t:
        return 1
    m = _AGE.search(t)
    return int(m.group(1)) if m else 0


def parse_board(url: str) -> dict | None:
    """Return {"host", "tenant", "site", "facets"} for a Workday careers URL. Query parameters
    become search filters, e.g. ?hiringCompany=… narrows the shared Federal Reserve board to one bank."""
    if not url:
        return None
    u = urlparse(url if "://" in url else "https://" + url)
    host = u.netloc
    parts = [p for p in u.path.split("/") if p and not LOCALE.match(p)]
    facets = {k: v for k, v in parse_qs(u.query).items()
              if k not in ("q", "source", "locale") and not k.startswith("utm")}
    if host.endswith("myworkdayjobs.com") and parts:
        return {"host": host, "tenant": host.split(".")[0], "site": parts[0], "facets": facets}
    if host.endswith("myworkdaysite.com") and len(parts) >= 3 and parts[0] == "recruiting":
        return {"host": host, "tenant": parts[1], "site": parts[2], "facets": facets}
    return None


def board_id(b: dict) -> str:
    facets = b.get("facets") or {}
    tail = "".join(f"?{k}={','.join(v)}" for k, v in sorted(facets.items()))
    return f"{b['tenant']}/{b['site']}{tail}"


def _cxs(b: dict) -> str:
    return f"https://{b['host']}/wday/cxs/{b['tenant']}/{b['site']}"


def _public_base(b: dict) -> str:
    if b["host"].endswith("myworkdaysite.com"):
        return f"https://{b['host']}/recruiting/{b['tenant']}/{b['site']}"
    return f"https://{b['host']}/{b['site']}"


def list_jobs(company: str, b: dict, keywords=None) -> list[Job]:
    """Read postings newest-first. `keywords` is accepted for a uniform interface but not used."""
    from ..models import JobList
    found: dict[str, Job] = {}
    stopped_early = False
    offset, total = 0, None
    while offset < MAX_JOBS:
        data = http.post_json(f"{_cxs(b)}/jobs", {
            "appliedFacets": b.get("facets") or {}, "limit": PAGE, "offset": offset, "searchText": "",
        })
        if total is None:                 # Workday only reports the total on the first page
            total = int(data.get("total") or 0)
        postings = data.get("jobPostings") or []
        for p in postings:
            path = p.get("externalPath") or ""
            if not path:
                continue
            job_id = path.rsplit("_", 1)[-1] if "_" in path else path
            job = Job(
                company=company, source="workday", board=board_id(b), job_id=job_id,
                title=(p.get("title") or "").strip(), location=p.get("locationsText") or "",
                url=_public_base(b) + path, posted=p.get("postedOn") or "",
            )
            job.extra.update({"path": path, "host": b["host"], "tenant": b["tenant"], "site": b["site"]})
            found.setdefault(job.job_id, job)
        offset += PAGE
        if not postings or offset >= total:
            break
        if RECENT_DAYS is not None and all(_age_days(p.get("postedOn") or "") > RECENT_DAYS for p in postings):
            stopped_early = True          # the rest are older; yesterday's run already saw them
            break
    out = JobList(found.values())
    out.truncated = stopped_early or offset >= MAX_JOBS
    return out


def fetch_details(job: Job) -> None:
    b = {"host": job.extra["host"], "tenant": job.extra["tenant"], "site": job.extra["site"]}
    data = http.get_json(f"{_cxs(b)}{job.extra['path']}")
    info = data.get("jobPostingInfo") or {}
    job.description = html_to_text(info.get("jobDescription") or "")
    locs = [info.get("location") or ""] + list(info.get("additionalLocations") or [])
    full = "; ".join([l for l in locs if l])
    if full:
        job.location = full
    remote_type = (info.get("remoteType") or "").lower()
    if remote_type:
        job.workplace = remote_type
        if "remote" in remote_type:
            job.remote = True
    if info.get("externalUrl"):
        job.url = info["externalUrl"]
    country = (info.get("country") or {}).get("descriptor") or ""
    if country:
        job.extra["country"] = country


def count(b: dict) -> int:
    data = http.post_json(f"{_cxs(b)}/jobs", {"appliedFacets": b.get("facets") or {}, "limit": 1, "offset": 0,
                                               "searchText": ""})
    return int(data.get("total") or 0)
