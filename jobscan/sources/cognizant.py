"""Cognizant's careers site: https://careers.cognizant.com/us-en/jobs/ (server-rendered, 50 a page)."""
from __future__ import annotations

import re
from urllib.parse import urlparse

from .. import http
from ..models import Job
from . import _web

SOURCE = "cognizant"
MAX_JOBS = 2500
TOTAL_RE = re.compile(r"\bof\s+([\d,]+)\s+matching jobs", re.I)
ID_RE = re.compile(r"/jobs/(\d+)/")


def parse_board(url: str) -> str | None:
    if "careers.cognizant.com" not in (url or ""):
        return None
    m = re.search(r"careers\.cognizant\.com/([a-z]{2}-[a-z]{2})/", url)
    return m.group(1) if m else "us-en"


def _list_url(board: str) -> str:
    return f"https://careers.cognizant.com/{board}/jobs/"


def _page(board: str, page: int) -> str:
    return http.get_page(f"{_list_url(board)}?pagesize=100&page={page}")[1]


def _parse(company: str, board: str, html: str) -> list[Job]:
    jobs = []
    for card in _web.soup(html).select(".card-job"):
        a = card.select_one("a.js-view-job") or card.select_one("a[href*='/jobs/']")
        if a is None:
            continue
        href = a.get("href") or ""
        m = ID_RE.search(href)
        if not m:
            continue
        items = [_web.text(li) for li in card.select("li.list-inline-item")]
        job = Job(
            company=company, source=SOURCE, board=board, job_id=m.group(1), title=_web.text(a),
            location=items[0] if items else "",
            url=href if href.startswith("http") else "https://careers.cognizant.com" + href,
        )
        if any("work from home" in i.lower() or "remote" in i.lower() for i in items):
            job.remote = True
            job.workplace = "remote"
        jobs.append(job)
    return jobs


def list_jobs(company: str, board: str, keywords=None) -> list[Job]:
    found: dict[str, Job] = {}
    page, total = 1, None
    while len(found) < MAX_JOBS:
        html = _page(board, page)
        if total is None:
            m = TOTAL_RE.search(_web.text(_web.soup(html).body))
            total = int(m.group(1).replace(",", "")) if m else MAX_JOBS
        batch = _parse(company, board, html)
        new = [j for j in batch if j.job_id not in found]
        for j in new:
            found[j.job_id] = j
        if not new or len(found) >= total:
            break
        page += 1
    return list(found.values())


def fetch_details(job: Job) -> None:
    _, html = http.get_page(job.url)
    page = _web.soup(html)
    if not _web.apply_json_ld(job, html):
        job.description = _web.block_text(page.select_one(".cms-content, main") or page.body)
    for li in page.select("li"):
        t = _web.text(li)
        if t.lower().startswith("work model"):          # "Work model Hybrid"
            job.workplace = t[len("work model"):].strip().lower()
            if "remote" in job.workplace:
                job.remote = True
            break


def count(board: str) -> int:
    m = TOTAL_RE.search(_web.text(_web.soup(_page(board, 1)).body))
    return int(m.group(1).replace(",", "")) if m else 0
