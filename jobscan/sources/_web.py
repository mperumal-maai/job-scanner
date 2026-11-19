"""Helpers shared by the readers that work from careers-site HTML rather than a JSON feed."""
from __future__ import annotations

import json
import re
from urllib.parse import urlparse

from bs4 import BeautifulSoup

from ..textutil import html_to_text

# Some sites entity-encode the "+" in the type attribute (application/ld&#x2B;json).
# Words used where a site has to be searched rather than read whole (nationwide searches at Amazon
# and Apple, and Avature boards). Titles are still filtered by config.json afterwards.
SEARCH_TERMS = ("program manager", "project manager", "implementation manager", "delivery manager",
                "PMO", "transformation")
# A posting that says in its own text that the role is remote.
REMOTE_TEXT = re.compile(r"\b(this (role|position|job) (is|can be|will be) (fully |100% )?(remote|virtual)|"
                         r"(fully|100%) remote|remote[- ]eligible|virtual (position|role|location)|"
                         r"work from (home|anywhere) in the (us|united states))\b", re.I)

_LD = re.compile(r"<script[^>]*application/ld(?:\+|&#x2B;|&#43;)json[^>]*>(.*?)</script>", re.S | re.I)


def soup(html: str) -> BeautifulSoup:
    return BeautifulSoup(html or "", "html.parser")


def text(el) -> str:
    return re.sub(r"\s+", " ", el.get_text(" ", strip=True)).strip() if el is not None else ""


def block_text(el) -> str:
    """Readable multi-line text of an element (keeps paragraph and list breaks)."""
    return html_to_text(str(el)) if el is not None else ""


def origin(url: str) -> str:
    u = urlparse(url if "://" in url else "https://" + url)
    return f"{u.scheme or 'https'}://{u.netloc}"


def slugify(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (s or "").lower()).strip("-")


def json_ld_job(html: str) -> dict:
    """The schema.org JobPosting embedded in a job page, or {}."""
    for raw in _LD.findall(html or ""):
        try:
            data = json.loads(raw.strip())
        except ValueError:
            continue
        items = data if isinstance(data, list) else data.get("@graph", [data]) if isinstance(data, dict) else []
        for item in items:
            if isinstance(item, dict) and item.get("@type") in ("JobPosting", ["JobPosting"]):
                return item
    return {}


def ld_location(jp: dict) -> tuple[str, str]:
    """(location text, country) from a JobPosting's jobLocation."""
    locs = jp.get("jobLocation") or []
    if isinstance(locs, dict):
        locs = [locs]
    names, country = [], ""
    for loc in locs:
        addr = (loc or {}).get("address") or {}
        if isinstance(addr, str):
            names.append(addr)
            continue
        c = addr.get("addressCountry") or ""
        if isinstance(c, dict):
            c = c.get("name") or ""
        parts = [addr.get("addressLocality"), addr.get("addressRegion"), c]
        name = ", ".join(p for p in parts if p) or (loc or {}).get("name") or ""
        if name:
            names.append(name)
        country = country or c
    return "; ".join(dict.fromkeys(names)), country


def apply_json_ld(job, html: str, keep_description: bool = False) -> bool:
    """Fill description, location, posted date and remote flag from a page's JobPosting. True if found."""
    jp = json_ld_job(html)
    if not jp:
        return False
    desc = jp.get("description") or ""
    for extra in ("responsibilities", "qualifications", "skills", "experienceRequirements"):
        v = jp.get(extra)
        if isinstance(v, str) and v and v not in desc:
            desc += "\n" + v
    if not keep_description or not job.description:
        job.description = html_to_text(desc)
    loc, country = ld_location(jp)
    if loc and not job.location:
        job.location = loc
    if country:
        job.extra.setdefault("country", country)
    if jp.get("datePosted") and not job.posted:
        job.posted = str(jp["datePosted"])
    if "TELECOMMUTE" in str(jp.get("jobLocationType") or "").upper():
        job.remote = True
        job.workplace = job.workplace or "remote"
    return True
