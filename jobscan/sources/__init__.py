"""Maps a company's careers URL (and, for sites on company domains, its Hiring system column)
to the reader that can read its job feed."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from . import (amazon, apple, ashby, atlassian, avature, cognizant, comeet, deel, eightfold, google, greenhouse,
               ibm, jibe, lever, oracle, radancy, rippling, shopify, smartrecruiters, successfactors, tesla,
               uber, workday)


@dataclass(frozen=True)
class Reader:
    system: str                                  # name shown in the sheet's Hiring system column
    source: str                                  # short name used in job keys
    module: Any
    detect: Callable[[str, str], Any]            # (url, system column lowercased) -> board or None


def _by_url(needle: str, module) -> Callable[[str, str], Any]:
    return lambda url, system: module.parse_board(url) if needle in url else None


def _by_url_or_system(needle: str, words: tuple[str, ...], module) -> Callable[[str, str], Any]:
    return lambda url, system: (module.parse_board(url)
                                if needle in url or any(w in system for w in words) else None)


def _oracle(url: str, system: str):
    if "oraclecloud.com" in url or system == "oracle recruiting cloud":
        return oracle.parse_board(url)
    return None


def _radancy(url: str, system: str):
    if "radancy" in system or "talentbrew" in system:
        return radancy.parse_board(url)
    return None


def _eightfold(url: str, system: str):
    # *.eightfold.ai sites are recognised from the URL. Sites on company domains need "Eightfold" in the
    # Hiring system column and the site's ?domain= in the URL (their pages don't name it).
    if "eightfold.ai" in url or ("eightfold" in system and "domain=" in url):
        return eightfold.parse_board(url)
    return None


READERS: list[Reader] = [
    # Applicant-tracking systems with public feeds, recognised from the URL
    Reader("Greenhouse", "greenhouse", greenhouse, _by_url("greenhouse.io", greenhouse)),
    Reader("Lever", "lever", lever, _by_url("lever.co", lever)),
    Reader("Ashby", "ashby", ashby, _by_url("ashbyhq.com", ashby)),
    Reader("SmartRecruiters", "smartrecruiters", smartrecruiters, _by_url("smartrecruiters.com", smartrecruiters)),
    Reader("Workday", "workday", workday, lambda url, system: workday.parse_board(url)),
    Reader("Rippling", "rippling", rippling, _by_url("ats.rippling.com", rippling)),
    Reader("Comeet", "comeet", comeet, _by_url("comeet.co", comeet)),
    Reader("Deel", "deel", deel, _by_url("jobs.deel.com", deel)),
    # Company career sites with their own job APIs
    Reader("Amazon Jobs", "amazon", amazon, _by_url("amazon.jobs", amazon)),
    Reader("Apple Jobs", "apple", apple, _by_url("jobs.apple.com", apple)),
    Reader("Google Careers", "google", google, lambda url, system: google.parse_board(url)),
    Reader("IBM Careers", "ibm", ibm, lambda url, system: ibm.parse_board(url)),
    Reader("Atlassian Careers", "atlassian", atlassian, lambda url, system: atlassian.parse_board(url)),
    Reader("Shopify Careers", "shopify", shopify, lambda url, system: shopify.parse_board(url)),
    Reader("Tesla Careers", "tesla", tesla, lambda url, system: tesla.parse_board(url)),
    Reader("Uber Careers", "uber", uber, lambda url, system: uber.parse_board(url)),
    Reader("Cognizant Careers", "cognizant", cognizant, lambda url, system: cognizant.parse_board(url)),
    # Career-site platforms, often on company domains: recognised from the URL or the system column
    Reader("Eightfold", "eightfold", eightfold, _eightfold),
    Reader("Avature", "avature", avature, _by_url_or_system("avature.net", ("avature",), avature)),
    Reader("Radancy", "radancy", radancy, _radancy),
    Reader("Jibe", "jibe", jibe, lambda url, system: jibe.parse_board(url) if "jibe" in system else None),
    Reader("SuccessFactors", "successfactors", successfactors,
           lambda url, system: successfactors.parse_board(url) if "successfactors" in system else None),
    Reader("Oracle Recruiting Cloud", "oracle", oracle, _oracle),
]

SUPPORTED = tuple(r.system for r in READERS)
SOURCE = {r.system: r.source for r in READERS}            # system name -> key prefix
MODULES = {r.source: r.module for r in READERS}            # key prefix -> module
BLOCKED_WORD = "blocked"     # put this in the Hiring system column to skip a site that refuses readers


@dataclass
class Feed:
    system: str
    board: Any              # str for most systems, dict for some
    module: Any

    @property
    def source(self) -> str:
        return SOURCE[self.system]

    @property
    def board_key(self) -> str:
        if hasattr(self.module, "board_id"):
            return self.module.board_id(self.board)
        return str(self.board)

    def list_jobs(self, company: str, keywords=None):
        return self.module.list_jobs(company, self.board, keywords)

    def count(self) -> int:
        return self.module.count(self.board)


def feed_for(url: str, system: str = "") -> Feed | None:
    """Pick a reader from the URL, or from the Hiring system column for sites on company domains."""
    url = (url or "").strip()
    sys_l = (system or "").strip().lower()
    if not url or BLOCKED_WORD in sys_l:
        return None
    for r in READERS:
        board = r.detect(url, sys_l)
        if board:
            return Feed(r.system, board, r.module)
    return None


def fetch_details(job) -> None:
    MODULES[job.source].fetch_details(job)
