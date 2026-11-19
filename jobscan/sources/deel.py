"""Deel job boards (Klarna): https://jobs.deel.com/job-boards/{company} or jobs.deel.com/{company}

The board page is drawn by script, but each company has a public sitemap listing every posting
(jobs.deel.com/{company}/sitemap.xml), and each posting page carries a schema.org JobPosting.
The reader reads the sitemap, then each posting page (about 100 requests for Klarna).
"""
from __future__ import annotations

import re

from .. import http
from ..models import Job, JobList
from . import _web

SOURCE = "deel"
BASE = "https://jobs.deel.com"
MAX_JOBS = 400
URL_RE = re.compile(r"jobs\.deel\.com/(?:job-boards/)?([A-Za-z0-9_.-]+)")
LOC_RE = re.compile(r"<loc>\s*([^<\s]+)\s*</loc>", re.I)
JOB_ID_RE = re.compile(r"/job-details/([0-9a-f-]{8,})", re.I)
RESERVED = {"job-boards", "sitemap.xml", "robots.txt"}


def parse_board(url: str) -> str | None:
    m = URL_RE.search(url or "")
    return m.group(1) if m and m.group(1).lower() not in RESERVED else None


def _posting_urls(board: str) -> list[str]:
    xml = http.get_text(f"{BASE}/{board}/sitemap.xml", headers={"Accept": "application/xml,text/xml,*/*"})
    locs = LOC_RE.findall(xml)
    nested = [l for l in locs if l.endswith(".xml")]
    for sub in nested[:10]:                       # a sitemap index: read the sitemaps it lists
        locs += LOC_RE.findall(http.get_text(sub, headers={"Accept": "application/xml,text/xml,*/*"}))
    return list(dict.fromkeys(l for l in locs if JOB_ID_RE.search(l)))


def _title_from_page(html: str) -> str:
    page = _web.soup(html)
    og = page.find("meta", attrs={"property": "og:title"})
    if og and og.get("content"):
        return og["content"].strip()
    return _web.text(page.find("h1")) or _web.text(page.find("title"))


def list_jobs(company: str, board: str, keywords=None) -> list[Job]:
    urls = _posting_urls(board)
    jobs, failed = [], 0
    for url in urls[:MAX_JOBS]:
        job_id = JOB_ID_RE.search(url).group(1)
        try:
            _, html = http.get_page(url)
        except Exception:
            failed += 1                              # one bad page shouldn't sink the board
            continue
        job = Job(company=company, source=SOURCE, board=board, job_id=job_id, title="", url=url)
        jp = _web.json_ld_job(html)
        job.title = str(jp.get("title") or "").strip() or _title_from_page(html)
        _web.apply_json_ld(job, html)
        if not job.title:
            continue
        jobs.append(job)
    if urls and not jobs:
        raise ValueError("Deel posting pages had no readable job data")
    # A page that couldn't be read mustn't make its posting look closed.
    return JobList(jobs, truncated=failed > 0 or len(urls) > MAX_JOBS)


def fetch_details(job: Job) -> None:
    """The posting page was already read while listing."""


def count(board: str) -> int:
    return len(_posting_urls(board))
