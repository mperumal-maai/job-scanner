"""Command-line entry point: python -m jobscan <run|dry-run|seed|discover|feeds>"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date

from . import digest, discover, resume_source, sheet, sheet_out
from .digest import Result, RunStats
from .filters import LocationFilter, TitleFilter
from .http import HttpError
from .models import Company, Job
from .scoring import Scorer, priority
from .sources import SOURCE, feed_for, fetch_details
from .models import Score
from .state import SeenStore, title_norm

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def log(msg: str) -> None:
    print(msg, flush=True)


def load_config(path: str | None = None) -> dict:
    with open(path or os.path.join(ROOT, "config.json"), encoding="utf-8") as fh:
        return json.load(fh)


def path(*parts: str) -> str:
    return os.path.join(os.environ.get("JOBSCAN_HOME", ROOT), *parts)


def read_resume(cfg: dict | None = None, stats: RunStats | None = None) -> str:
    """The baseline resume from Drive when the service account can read it, else profile/resume.md."""
    folder = (cfg or {}).get("resume_folder_id")
    info = sheet.service_account_info()
    if folder and info:
        try:
            text, name = resume_source.fetch(info, folder)
            log(f"Scoring against {name} from the Drive baseline folder")
            return text
        except Exception as exc:
            msg = f"Couldn't read the resume from Drive ({short_error(exc)}); used profile/resume.md"
            log(msg)
            if stats is not None:
                stats.notes.append(msg)
    p = path("profile", "resume.md")
    if not os.path.exists(p):
        raise SystemExit("profile/resume.md is missing. Paste your resume text into it.")
    with open(p, encoding="utf-8") as fh:
        return fh.read()


def load_sheet(cfg: dict):
    sheet_id = os.environ.get("SHEET_ID", "").strip()
    if not sheet_id and not os.environ.get("SHEET_COMPANIES_CSV"):
        raise SystemExit("SHEET_ID is not set. Add it as a repository secret (see README).")
    tabs, gids = cfg.get("sheet_tabs", {}), cfg.get("sheet_gids", {})
    companies = sheet.load_companies(sheet_id, tabs.get("companies", "Companies"), gids.get("companies", 0))
    profile = sheet.load_profile(sheet_id, tabs.get("profile", "Search profile"), gids.get("profile", 1))
    return companies, profile


def short_error(exc: Exception) -> str:
    if isinstance(exc, HttpError):
        return f"HTTP {exc.status}"
    name = type(exc).__name__
    return "timed out" if "Timeout" in name else name


def plan_feeds(companies: list[Company], discovered: dict, only: str | None = None):
    """Decide which feed to read for each included company. Returns (plans, not_scanned, via_discovery)."""
    plans, not_scanned, via_disc, seen_boards = [], [], 0, {}
    for c in companies:
        if not c.include:
            continue
        if only and c.name.lower() != only.lower():
            continue
        feed = feed_for(c.url, c.system)
        from_disc = False
        if feed is None and c.name in discovered:
            d = discovered[c.name]
            feed = feed_for(d.get("url", ""), d.get("system", ""))
            from_disc = feed is not None
        if feed is None:
            not_scanned.append((c.name, c.system or "no careers URL"))
            continue
        key = (feed.system, feed.board_key.lower())
        if key in seen_boards:          # e.g. Google and Alphabet share one board
            continue
        seen_boards[key] = c.name
        via_disc += from_disc
        plans.append((c, feed))
    return plans, not_scanned, via_disc




def collect(plans, cfg: dict, stats: RunStats) -> tuple[list[Job], set[str]]:
    """Read every feed. Also returns the key prefixes of feeds read in full (not failed, not cut
    off at their size cap): only those can tell that a posting has come down."""
    complete: set[str] = set()

    def fetch(plan):
        c, feed = plan
        try:
            jobs = feed.list_jobs(c.name)
            return c, jobs, None
        except Exception as exc:
            return c, [], exc

    all_jobs: dict[str, Job] = {}
    for c, jobs, err in run_with_second_pass(plans, fetch, lambda r: _rate_limited(r[2]), cfg):
        if True:
            if err is not None:
                stats.feed_errors.append((c.name, short_error(err)))
                log(f"  ! {c.name}: {short_error(err)}")
                continue
            stats.companies_scanned += 1
            feed = next(f for cc, f in plans if cc is c)
            truncated = getattr(jobs, "truncated", None)
            if truncated is None:
                truncated = len(jobs) >= getattr(feed.module, "MAX_JOBS", float("inf"))
            if not truncated:
                complete.add(f"{SOURCE[feed.system]}:{feed.board_key}:")
            for j in jobs:
                all_jobs.setdefault(j.key, j)
    return list(all_jobs.values()), complete


def _details(job: Job) -> tuple[Job, Exception | None]:
    try:
        fetch_details(job)
        return job, None
    except Exception as exc:
        return job, exc


def run(mode: str = "run", only_company: str | None = None, limit_companies: int | None = None,
        cfg: dict | None = None) -> int:
    t0 = time.time()
    cfg = cfg or load_config()
    today = os.environ.get("JOBSCAN_TODAY") or date.today().isoformat()
    companies, profile = load_sheet(cfg)
    if limit_companies:
        companies = companies[:limit_companies]
    discovered = discover.feeds_from_cache(discover.load_cache(path("data", "discovered.json")))

    stats = RunStats(date=today, mode=mode, companies_total=sum(1 for c in companies if c.include))
    plans, stats.not_scanned, stats.via_discovery = plan_feeds(companies, discovered, only_company)
    log(f"Reading {len(plans)} job feeds ({len(stats.not_scanned)} companies have no readable feed yet)")
    from .sources import workday as _wd
    if os.path.exists(path("data", "seen.json")):       # after the first run, only recent Workday postings
        _wd.RECENT_DAYS = int(cfg.get("workday_recent_days", 7))
    jobs, complete_feeds = collect(plans, cfg, stats)
    stats.postings_seen = len(jobs)

    titles = TitleFilter(cfg["title_include"], cfg["title_exclude"], profile.titles)
    places = LocationFilter(cfg["nyc_area_terms"], cfg["non_us_terms"], cfg["us_terms"], cfg.get("remote_home_terms"))
    matched = [j for j in jobs if titles.matches(j.title)]
    stats.title_matches = len(matched)

    store = SeenStore(path("data", "seen.json"))
    stats.first_run = not store.exists
    new = [j for j in matched if store.is_new(j.key)]
    stats.new_matches = len(new)
    log(f"{len(jobs)} postings, {len(matched)} title matches, {len(new)} new")

    # Everything currently listed refreshes its last_seen date; postings missing twice in a row close.
    for j in matched:
        if not store.is_new(j.key):
            store.mark(j.key, j.company, j.title, j.url, today)
    closed, reopened = store.update_presence({j.key for j in matched}, complete_feeds,
                                             int(cfg.get("close_after_missed_scans", 2)))

    if mode == "seed":
        info = require_service_account()
        sheet_out.sync_network(os.environ["SHEET_ID"], info, path("data", "network.csv"))
        for j in new:
            store.mark(j.key, j.company, j.title, j.url, today)
        store.prune(today, int(cfg.get("forget_after_days", 60)))
        store.save()
        log(f"Seeded {len(new)} postings as already seen. Tomorrow's run will only report newer ones.")
        return 0

    candidates, rejected = [], []
    for j in new:
        (rejected if places.verdict(j) == "reject" else candidates).append(j)

    cap = int(cfg.get("max_scored_first_run" if stats.first_run else "max_scored_per_run", 300))
    candidates.sort(key=lambda j: -priority(j, profile))
    to_score, carried = candidates[:cap], candidates[cap:]
    stats.carried_over = len(carried)

    with ThreadPoolExecutor(max_workers=int(cfg.get("fetch_workers", 8))) as pool:
        detailed = list(pool.map(_details, to_score))
    ready = []
    for j, err in detailed:
        if err is not None:
            j.extra["detail_error"] = short_error(err)
        if places.verdict(j) == "reject":
            rejected.append(j)
        else:
            ready.append(j)

    # Duplicate postings (the same title at the same company, usually one per city) are scored once:
    # twins in this run share the first one's score, and later twins reuse the remembered score.
    unique, twins, reused = [], {}, []
    for j in ready:
        k = (j.company.lower(), title_norm(j.title))
        if k in twins:
            twins[k].append(j)
            continue
        prior = store.scored_twin(j.company, k[1])
        if prior:
            fields = Score.__dataclass_fields__
            reused.append(Result(j, Score(**{f: v for f, v in prior.items() if f in fields})))
            continue
        twins[k] = []
        unique.append(j)
    ready = unique

    scorer = Scorer(os.environ.get("ANTHROPIC_API_KEY"), cfg.get("model", "claude-haiku-5-5"), profile,
                    read_resume(cfg, stats), int(cfg.get("description_chars", 7000)))
    if scorer.offline:
        log("ANTHROPIC_API_KEY is not set: using an offline keyword estimate instead of Claude.")

    def score(job: Job):
        try:
            return job, scorer.score(job), None
        except Exception as exc:
            return job, None, exc

    results: list[Result] = []
    with ThreadPoolExecutor(max_workers=int(cfg.get("score_workers", 4))) as pool:
        for job, s, err in pool.map(score, ready):
            if err is not None:
                stats.score_errors.append((job.company, job.title, short_error(err)))
                scorer.usage.errors += 1
                continue
            results.append(Result(job, s))
            store.mark(job.key, job.company, job.title, job.url, today, s.to_dict())
            for twin in twins.get((job.company.lower(), title_norm(job.title)), []):
                reused.append(Result(twin, s))
    stats.scored = len(results)
    for r in reused:
        results.append(r)
        store.mark(r.job.key, r.job.company, r.job.title, r.job.url, today, r.score.to_dict())
    stats.duplicates = len(reused)
    stats.usage = "" if scorer.offline else scorer.usage.summary()

    for j in rejected:
        store.mark(j.key, j.company, j.title, j.url, today)

    min_fit, strong = int(cfg.get("min_fit_to_show", 6)), int(cfg.get("strong_fit", 8))
    md = digest.to_markdown(stats, results, min_fit, strong)
    strong_l, good_l, _ = digest.bucket(results, min_fit, strong)
    subj = digest.subject(stats, strong_l, good_l)

    if mode == "dry-run":
        print("\n" + md)
        log(f"Dry run finished in {time.time() - t0:.0f}s. Nothing was saved or added to the dashboard.")
        return 0

    # The dashboard rows go in first: if the sheet can't be written, nothing is marked as seen and
    # the same postings are tried again next run.
    info = require_service_account()
    sheet_id = os.environ["SHEET_ID"]
    sheet_out.sync_network(sheet_id, info, path("data", "network.csv"))
    linked = sheet_out.link_logged(sheet_id, info, results)
    if linked:
        stats.notes.append(f"{linked} job{'s' if linked != 1 else ''} you logged yourself matched to the scan")
    added = sheet_out.publish_jobs(sheet_id, info, results, today, min_fit)
    stats.closed = sheet_out.mark_postings(sheet_id, info, closed, reopened, today)
    sheet_out.log_scan(sheet_id, info, stats, added)
    log(f"Added {added} jobs to the dashboard (Jobs tab).")

    store.prune(today, int(cfg.get("forget_after_days", 60)))
    store.save()
    digest.save_report(path("reports", f"{today}.md"), md)
    digest.save_report(path("reports", "latest.md"), md)
    log(f"Done in {time.time() - t0:.0f}s: {subj}")
    return 0


def require_service_account() -> dict:
    info = sheet.service_account_info()
    if not info:
        raise SystemExit(
            "GOOGLE_SERVICE_ACCOUNT_JSON is not set. The scanner needs a service account with Editor "
            "access to the sheet to add jobs to the dashboard (see README, step 2).")
    return info


def run_discover(limit: int | None = None, cfg: dict | None = None) -> int:
    cfg = cfg or load_config()
    today = os.environ.get("JOBSCAN_TODAY") or date.today().isoformat()
    companies, _ = load_sheet(cfg)
    cache, found = discover.run(companies, path("data", "discovered.json"),
                                int(cfg.get("discovery_recheck_days", 30)),
                                int(cfg.get("fetch_workers", 8)), limit)
    md, csv_text = discover.report(cache, companies, today)
    digest.save_report(path("reports", f"discovery-{today}.md"), md)
    digest.save_report(path("reports", "discovery-latest.csv"), csv_text)
    high = sum(1 for e in found if e.get("confidence") == "high")
    low = sum(1 for e in found if e.get("confidence") == "low")
    log(f"Checked {len(found)} companies: {high} feeds found, {low} to confirm. Saved reports/discovery-{today}.md")
    return 0



def _rate_limited(err) -> bool:
    return err is not None and ("429" in str(getattr(err, "status", "")) or "HTTP 429" in str(err))


def run_with_second_pass(plans, fn, is_rate_limited, cfg: dict) -> list:
    """Run fn over plans in parallel, then retry the ones a site refused with HTTP 429: after a
    pause, one at a time and slowly. Workday limits how fast one machine may ask across all its
    companies, so the refusals land on different companies each run; a slow second pass gets most."""
    with ThreadPoolExecutor(max_workers=int(cfg.get("fetch_workers", 8))) as pool:
        results = list(pool.map(fn, plans))
    retry = [i for i, r in enumerate(results) if is_rate_limited(r)]
    if retry:
        pause = float(cfg.get("rate_limit_pause", 60))
        log(f"{len(retry)} feed(s) refused with HTTP 429; trying them again one at a time in {pause:.0f}s.")
        time.sleep(pause)
        from . import http as _http
        with _http._refused_lock:
            _http._refused.clear()
        saved, _http.RATE_LIMIT_RETRIES = _http.RATE_LIMIT_RETRIES, 0   # one try each: no long waits
        try:
            for i in retry:
                results[i] = fn(plans[i])
                time.sleep(float(cfg.get("rate_limit_gap", 2)))
        finally:
            _http.RATE_LIMIT_RETRIES = saved
    return results


def run_feeds(limit: int | None = None, only: str | None = None, cfg: dict | None = None) -> int:
    """Check every feed responds and print how many jobs it has. Nothing is scored or saved."""
    cfg = cfg or load_config()
    companies, _ = load_sheet(cfg)
    discovered = discover.feeds_from_cache(discover.load_cache(path("data", "discovered.json")))
    plans, not_scanned, _ = plan_feeds(companies, discovered, only)
    if limit:
        plans = plans[:limit]

    def check(plan):
        c, feed = plan
        try:
            return c.name, feed.system, str(feed.count()), ""
        except Exception as exc:
            return c.name, feed.system, "-", short_error(exc)

    ok = 0
    for name, system, n, err in run_with_second_pass(plans, check, lambda r: "HTTP 429" in r[3], cfg):
        if True:
            ok += not err
            print(f"{'OK ' if not err else 'ERR'}  {name:40.40}  {system:24}  {n:>6}  {err}")
    print(f"\n{ok} of {len(plans)} feeds responded. {len(not_scanned)} included companies have no readable feed yet.")
    return 0 if ok == len(plans) else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="jobscan", description="Daily job scanner")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, help_text in (("run", "scan, score, add jobs to the dashboard and save state"),
                            ("dry-run", "scan and score, print the results; nothing saved"),
                            ("seed", "mark every current posting as seen without scoring (skip the backlog)")):
        p = sub.add_parser(name, help=help_text)
        p.add_argument("--company", help="only scan this company (exact name from the sheet)")
        p.add_argument("--limit-companies", type=int, help="only use the first N companies in the sheet")
    p = sub.add_parser("discover", help="look for job feeds for companies that don't have one yet")
    p.add_argument("--limit", type=int)
    p = sub.add_parser("feeds", help="check each job feed responds")
    p.add_argument("--limit", type=int)
    p.add_argument("--company")
    args = ap.parse_args(argv)

    if args.cmd in ("run", "dry-run", "seed"):
        return run(args.cmd, args.company, args.limit_companies)
    if args.cmd == "discover":
        return run_discover(args.limit)
    if args.cmd == "feeds":
        return run_feeds(args.limit, args.company)
    return 2


if __name__ == "__main__":
    sys.exit(main())
