"""Google careers (google.com/about/careers). Result pages embed their data in AF_initDataCallback.

Two searches: every posting in New York (or the URL's ?location= parameter), and every US posting
open to remote work (the site's "remote eligible" filter). Each posting's own note says where it can
be done remotely ("Remote location: Texas, USA"); those places go in remote_places, and the location
rule keeps a role only if one is home or the whole US. Descriptions come with the results.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from urllib.parse import parse_qs, quote, urlparse

from .. import http
from ..models import Job, JobList
from ..textutil import html_to_text
from ._web import slugify

SOURCE = "google"
BASE = "https://www.google.com/about/careers/applications/jobs/results"
CITY_CAP = 1500            # postings read from the city search
REMOTE_PAGES = 60          # pages (20 postings each) read from the US remote search
US = "United States"
REMOTE_NOTE = re.compile(r"remote locations?(?:\(s\))?:\s*([^.<]*)", re.I)
DATA_RE = re.compile(r"AF_initDataCallback\(\{key: 'ds:1'.*?data:(.*?), sideChannel: \{\}\}\);", re.S)


def parse_board(url: str) -> str | None:
    if "google.com/about/careers" not in (url or "") and "careers.google.com" not in (url or ""):
        return None
    return (parse_qs(urlparse(url).query).get("location") or ["New York, NY, USA"])[0]


def page_data(html: str) -> list:
    m = DATA_RE.search(html or "")
    if not m:
        raise ValueError("Google careers page did not include job data")
    return json.loads(m.group(1))


def _at(seq, *path):
    for i in path:
        if not isinstance(seq, list) or len(seq) <= i:
            return None
        seq = seq[i]
    return seq


def board_id(location: str) -> str:
    return "us"


def _page(location: str, page: int, remote: bool = False) -> tuple[list, int, int]:
    url = f"{BASE}?location={quote(location)}&page={page}" + ("&has_remote=true&sort_by=date" if remote else "")
    _, html = http.get_page(url)
    data = page_data(html)
    return data[0] or [], int(_at(data, 2) or 0), int(_at(data, 3) or 20)


def _job(company: str, t: list) -> Job:
    jid, title = str(t[0]), (t[1] or "").strip()
    locs = [l[0] for l in (_at(t, 9) or []) if isinstance(l, list) and l]
    note = html_to_text(_at(t, 18, 1) or "")           # "In-office locations: …; Remote location(s): United States"
    sections = [(_at(t, i, 1) or "") for i in (10, 3, 4, 19)]
    ts = _at(t, 12, 0)
    job = Job(
        company=company, source=SOURCE, board="us", job_id=jid, title=title,
        location="; ".join(locs), url=f"{BASE}/{jid}-{slugify(title)}",
        posted=datetime.fromtimestamp(ts, timezone.utc).date().isoformat() if isinstance(ts, (int, float)) else "",
        description=html_to_text("\n".join(s for s in sections if s)),
    )
    m = REMOTE_NOTE.search(note)
    places = [p.strip() for p in m.group(1).split(";") if p.strip()] if m else []
    if places:
        job.remote = True
        job.workplace = "remote"
        job.extra["remote_places"] = places
        job.location = "; ".join(x for x in (job.location, f"Remote: {'; '.join(places)}") if x)
    elif any("remote" in l.lower() for l in locs):
        job.remote = True
    if note:
        job.description = note + "\n\n" + job.description
    return job


def _search(company: str, location: str, remote: bool, max_pages: int, found: dict) -> bool:
    """Read one search into `found`. Returns True if it stopped at its cap."""
    for page in range(1, max_pages + 1):
        rows, total, size = _page(location, page, remote)
        for t in rows:
            if isinstance(t, list) and len(t) > 1:
                job = _job(company, t)
                found.setdefault(job.job_id, job)
        if not rows or page * size >= total:
            return False
    return True


def list_jobs(company: str, location: str, keywords=None) -> list[Job]:
    found: dict[str, Job] = {}
    truncated = _search(company, location, False, CITY_CAP // 20, found)
    truncated |= _search(company, US, True, REMOTE_PAGES, found)
    return JobList(found.values(), truncated=truncated)


def fetch_details(job: Job) -> None:
    """Result pages already include the description, qualifications and responsibilities."""


def count(location: str) -> int:
    return _page(location, 1)[1]
