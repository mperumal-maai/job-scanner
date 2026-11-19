"""Finds readable job feeds for companies the sheet doesn't have one for yet.

Two methods:
1. Read the company's careers page and look for links to a supported hiring system.
   A hit here is high confidence: the company's own page points to it.
2. If that finds nothing, try likely board names (e.g. "morganstanley") on Greenhouse, Lever and
   Ashby. Greenhouse returns the board's company name, so a close name match is high confidence;
   Lever and Ashby don't, so their hits go on a review list instead of being used automatically.

Results are cached in data/discovered.json. High-confidence feeds are used by the daily scan.
"""
from __future__ import annotations

import json
import os
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from difflib import SequenceMatcher

from . import http
from .models import Company
from .sources import ashby, feed_for, greenhouse, lever

PATTERNS = [
    ("Greenhouse", re.compile(r"(?:boards|job-boards)(?:\.eu)?\.greenhouse\.io/(?:embed/job_board(?:/js)?\?for=)?([A-Za-z0-9_-]+)"),
     "https://job-boards.greenhouse.io/{0}"),
    ("Lever", re.compile(r"jobs\.(?:eu\.)?lever\.co/([A-Za-z0-9_.-]+)"), "https://jobs.lever.co/{0}"),
    ("Ashby", re.compile(r"jobs\.ashbyhq\.com/([A-Za-z0-9_.%-]+)"), "https://jobs.ashbyhq.com/{0}"),
    ("SmartRecruiters", re.compile(r"(?:careers|jobs)\.smartrecruiters\.com/([A-Za-z0-9_-]+)"),
     "https://careers.smartrecruiters.com/{0}"),
    ("Workday", re.compile(r"([a-z0-9-]+\.wd\d+\.myworkdayjobs\.com)/(?:[a-z]{2}-[A-Z]{2}/)?([A-Za-z0-9_-]+)"),
     "https://{0}/{1}"),
    ("Oracle Recruiting Cloud",
     re.compile(r"([a-z0-9-]+\.fa\.[a-z0-9-]+\.oraclecloud\.com)/hcmUI/CandidateExperience/[a-z]{2}/sites/([A-Za-z0-9_]+)"),
     "https://{0}/hcmUI/CandidateExperience/en/sites/{1}"),
    ("Rippling", re.compile(r"ats\.rippling\.com/(?:[a-z]{2}-[A-Z]{2}/)?([A-Za-z0-9_-]+)"), "https://ats.rippling.com/{0}/jobs"),
    ("Comeet", re.compile(r"comeet\.(?:co|com)/jobs/([A-Za-z0-9_.-]+/[A-Za-z0-9_.]+)"), "https://www.comeet.com/jobs/{0}"),
    ("Eightfold", re.compile(r"((?!static\.|app\.|cdn\.|www\.)[a-z0-9-]+\.eightfold\.ai)"), "https://{0}/careers"),
]
IGNORE_SLUGS = {"embed", "js", "jobs", "job", "api", "v1", "boards", "www", "careers", "en", "en-us", "search"}

UNSUPPORTED = [
    ("Phenom", re.compile(r"phenompeople|phenom\.com|cdn\.phenompeople", re.I)),
    ("iCIMS", re.compile(r"\.icims\.com", re.I)),
    ("Avature", re.compile(r"avature\.net", re.I)),
    ("SAP SuccessFactors", re.compile(r"successfactors\.(?:com|eu)|jobs\.sap\.com|rmk-map", re.I)),
    ("Taleo", re.compile(r"taleo\.net", re.I)),
    ("BambooHR", re.compile(r"bamboohr\.com/careers", re.I)),
    ("Jobvite", re.compile(r"jobs\.jobvite\.com", re.I)),
]

NAME_SUFFIXES = re.compile(
    r"\b(inc|incorporated|corp|corporation|co|company|llc|ltd|plc|group|holdings|technologies|"
    r"technology|labs|the|and|&)\b\.?", re.I)


def normalize(name: str) -> str:
    n = NAME_SUFFIXES.sub(" ", (name or "").lower())
    return re.sub(r"[^a-z0-9]", "", n)


def slug_guesses(name: str) -> list[str]:
    base = NAME_SUFFIXES.sub(" ", (name or "").lower())
    words = re.findall(r"[a-z0-9]+", base)
    if not words:
        return []
    guesses = ["".join(words), "-".join(words)]
    full = re.findall(r"[a-z0-9]+", (name or "").lower())
    guesses.append("".join(full))
    return list(dict.fromkeys(g for g in guesses if len(g) >= 3))


def similar(a: str, b: str) -> float:
    a, b = normalize(a), normalize(b)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    return SequenceMatcher(None, a, b).ratio()


def scan_html(final_url: str, page: str) -> tuple[list[tuple[str, str]], str]:
    """Return ([(system, url)], unsupported_system_name)."""
    hits = []
    haystack = final_url + "\n" + page
    for system, rx, fmt in PATTERNS:
        for m in rx.finditer(haystack):
            groups = m.groups()
            if groups[-1].lower() in IGNORE_SLUGS:
                continue
            hits.append((system, fmt.format(*groups)))
    hits = list(dict.fromkeys(hits))
    unsupported = ""
    if not hits:
        for name, rx in UNSUPPORTED:
            if rx.search(haystack):
                unsupported = name
                break
    return hits, unsupported


def _verify(url: str, system: str) -> int | None:
    feed = feed_for(url, system)
    if not feed:
        return None
    try:
        return feed.count()
    except Exception:
        return None


def discover_one(c: Company) -> dict:
    today = date.today().isoformat()
    entry = {"company": c.name, "checked": today, "system": "", "url": "", "confidence": "",
             "method": "", "jobs": None, "note": ""}

    if c.url:
        try:
            final_url, page = http.get_page(c.url)
            hits, unsupported = scan_html(final_url, page)
            for system, url in hits:
                n = _verify(url, system)
                if n is not None:
                    entry.update(system=system, url=url, confidence="high", method="careers page", jobs=n)
                    return entry
            if unsupported:
                entry.update(system=unsupported, note=f"Uses {unsupported}, which the scanner can't read yet")
                return entry
        except Exception as exc:
            entry["note"] = f"Careers page didn't load ({type(exc).__name__})"

    for slug in slug_guesses(c.name):
        try:
            name = greenhouse.board_name(slug)
            if name:
                sim = similar(name, c.name)
                n = greenhouse.count(slug)
                entry.update(system="Greenhouse", url=f"https://job-boards.greenhouse.io/{slug}",
                             confidence="high" if sim >= 0.85 else "low", method="name guess",
                             jobs=n, note=f"Board name: {name}")
                return entry
        except Exception:
            pass
        for system, module, fmt in (("Lever", lever, "https://jobs.lever.co/{0}"),
                                    ("Ashby", ashby, "https://jobs.ashbyhq.com/{0}")):
            try:
                n = module.count(slug)
            except Exception:
                continue
            if n:
                entry.update(system=system, url=fmt.format(slug), confidence="low",
                             method="name guess", jobs=n,
                             note="Board found by guessing its name; open it to confirm it's the right company")
                return entry
    if not entry["note"]:
        entry["note"] = "No readable job feed found"
    return entry


def load_cache(path: str) -> dict:
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as fh:
        return (json.load(fh) or {}).get("companies", {})


def save_cache(path: str, cache: dict) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump({"version": 1, "companies": cache}, fh, indent=1, sort_keys=True)
    os.replace(tmp, path)


def needs_discovery(c: Company) -> bool:
    return c.include and feed_for(c.url, c.system) is None and c.system not in ("Government job portal",)


def run(companies: list[Company], cache_path: str, recheck_days: int = 30, workers: int = 8,
        limit: int | None = None) -> tuple[dict, list[dict]]:
    cache = load_cache(cache_path)
    cutoff = (date.today() - timedelta(days=recheck_days)).isoformat()
    todo = [c for c in companies if needs_discovery(c)
            and (cache.get(c.name, {}).get("checked", "") < cutoff
                 or cache.get(c.name, {}).get("source_url", "") != c.url)]
    if limit:
        todo = todo[:limit]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        found = list(pool.map(discover_one, todo))
    for c, e in zip(todo, found):
        e["source_url"] = c.url
        cache[c.name] = e
    save_cache(cache_path, cache)
    return cache, found


def report(cache: dict, companies: list[Company], today: str) -> tuple[str, str]:
    """Return (markdown, csv) describing what discovery knows about companies without a feed."""
    wanted = {c.name for c in companies if needs_discovery(c)}
    rows = [cache[n] for n in sorted(wanted, key=str.lower) if n in cache]
    auto = [r for r in rows if r.get("confidence") == "high"]
    review = [r for r in rows if r.get("confidence") == "low"]
    unsupported = [r for r in rows if not r.get("url") and r.get("system")]
    none = [r for r in rows if not r.get("url") and not r.get("system")]
    unchecked = sorted(wanted - set(cache), key=str.lower)

    md = [f"# Careers-page discovery — {today}", "",
          f"{len(wanted)} included companies have no readable job feed in the sheet.", "",
          f"- Found and used automatically by the daily scan: **{len(auto)}**",
          f"- Found but need you to confirm: **{len(review)}**",
          f"- Use a hiring system the scanner can't read yet: **{len(unsupported)}**",
          f"- Nothing found: **{len(none)}**" + (f"; not checked yet: **{len(unchecked)}**" if unchecked else ""),
          "", "Copy rows from `reports/discovery-latest.csv` into the Companies tab to make a find permanent.", ""]

    def table(title, items, cols):
        if not items:
            return []
        out = [f"## {title}", "", "| " + " | ".join(h for h, _ in cols) + " |",
               "|" + "---|" * len(cols)]
        for r in items:
            out.append("| " + " | ".join(str(f(r)).replace("|", "/") for _, f in cols) + " |")
        return out + [""]

    md += table("Used automatically", auto, [("Company", lambda r: r["company"]), ("System", lambda r: r["system"]),
                                             ("Feed", lambda r: r["url"]), ("Open jobs", lambda r: r.get("jobs"))])
    md += table("Please confirm (open the link: is it the right company?)", review,
                [("Company", lambda r: r["company"]), ("System", lambda r: r["system"]),
                 ("Feed", lambda r: r["url"]), ("Note", lambda r: r.get("note", ""))])
    md += table("Hiring system not supported yet", unsupported,
                [("Company", lambda r: r["company"]), ("System", lambda r: r["system"])])
    md += table("Nothing found", none, [("Company", lambda r: r["company"]), ("Note", lambda r: r.get("note", ""))])

    import csv
    import io
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Company", "Careers page URL", "Hiring system", "Confidence", "Note"])
    for r in auto + review + unsupported:
        w.writerow([r["company"], r.get("url", ""), r.get("system", ""), r.get("confidence", ""), r.get("note", "")])
    return "\n".join(md) + "\n", buf.getvalue()


def feeds_from_cache(cache: dict) -> dict[str, dict]:
    """High-confidence discoveries the daily scan should use, keyed by company name."""
    return {k: v for k, v in cache.items() if v.get("confidence") == "high" and v.get("url")}
