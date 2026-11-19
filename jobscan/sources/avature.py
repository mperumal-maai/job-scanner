"""Avature career sites: Deloitte, Lenovo (Delta and Jacobs block automated readers).

Avature boards have no JSON feed, so the reader runs the site's own keyword search for each of
KEYWORDS and reads the result pages (10 postings each). Titles are then filtered as usual.
"""
from __future__ import annotations

import re
from urllib.parse import urlparse

from .. import http
from ..models import Job
from . import _web

SOURCE = "avature"
PAGE = 10
MAX_PAGES = 40            # per keyword
MAX_JOBS = 1200
KEYWORDS = ("program manager", "project manager", "PMO", "transformation", "implementation")
TOTAL_RE = re.compile(r"([\d,]+)\s+(?:jobs|results)", re.I)


def parse_board(url: str) -> dict | None:
    if not url:
        return None
    u = urlparse(url if "://" in url else "https://" + url)
    if not u.netloc:
        return None
    path = u.path
    i = path.lower().find("/careers")
    prefix = path[: i + len("/careers")] if i >= 0 else "/careers"
    return {"base": f"https://{u.netloc}", "prefix": prefix}


def board_id(b: dict) -> str:
    return urlparse(b["base"]).netloc


def _search_url(b: dict) -> str:
    return f"{b['base']}{b['prefix']}/SearchJobs/"


def _parse(company: str, b: dict, html: str) -> list[Job]:
    jobs = []
    for art in _web.soup(html).select("article.article--result, article[class*='article--result']"):
        a = art.select_one("h3 a[href*='/JobDetail/']") or art.select_one("a[href*='/JobDetail/']")
        if a is None:
            continue
        href = a.get("href") or ""
        job_id = href.rstrip("/").rsplit("/", 1)[-1]
        sub = art.select_one("[class*='subtitle']")
        spans = [_web.text(s) for s in (sub.find_all("span") if sub else [])]
        posted = next((x[len("Posted"):].strip() for x in spans if x.lower().startswith("posted")), "")
        places = [x for x in spans if x and not re.match(r"(?i)(req\b|posted\b)", x)]
        # Deloitte: "Deloitte US | Deloitte & Touche LLP | City, State, Country"; Lenovo: "Country, State, City"
        location = next((x for x in reversed(places) if "," in x), places[-1] if places else "")
        jobs.append(Job(
            company=company, source=SOURCE, board=board_id(b), job_id=job_id, title=_web.text(a),
            location=location, url=href if href.startswith("http") else b["base"] + href, posted=posted,
        ))
    return jobs


def _keyword(company: str, b: dict, keyword: str, found: dict) -> None:
    total = None
    for page in range(MAX_PAGES):
        _, html = http.get_page(f"{_search_url(b)}?search={keyword.replace(' ', '+')}&jobOffset={page * PAGE}")
        if total is None:
            m = TOTAL_RE.search(_web.text(_web.soup(html).body) if "<body" in html else html)
            total = int(m.group(1).replace(",", "")) if m else 10 ** 6
        batch = _parse(company, b, html)
        for j in batch:
            found.setdefault(j.job_id, j)
        if len(batch) < PAGE or (page + 1) * PAGE >= total:
            break


def list_jobs(company: str, b: dict, keywords=None) -> list[Job]:
    found: dict[str, Job] = {}
    for kw in keywords or KEYWORDS:
        if len(found) >= MAX_JOBS:
            break
        _keyword(company, b, kw, found)
    return list(found.values())[:MAX_JOBS]


def fetch_details(job: Job) -> None:
    _, html = http.get_page(job.url)
    if _web.apply_json_ld(job, html) and job.description:
        return
    page = _web.soup(html)
    body = page.select_one(".article--details") or page.select_one("main") or page.body
    job.description = _web.block_text(body)


def count(b: dict) -> int:
    _, html = http.get_page(_search_url(b))
    m = TOTAL_RE.search(html)
    return int(m.group(1).replace(",", "")) if m else len(_parse("", b, html))
