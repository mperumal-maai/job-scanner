"""Writes scan results into the Google Sheet tabs the dashboard reads: Jobs, Network and Scan log."""
from __future__ import annotations

import csv
import os
from datetime import datetime, timezone

from . import linkmatch, sheet
from .digest import Result, RunStats

JOBS_TAB = "Jobs"
NETWORK_TAB = "Network"
LOG_TAB = "Scan log"

# Column order of the Jobs tab. The dashboard reads these by header name, so new columns can be
# added at the end without breaking it.
JOBS_HEADER = ["Key", "Found", "Company", "Title", "Location", "Work mode", "Pay", "Fit", "Why it fits",
               "Gaps", "Lead with", "Flags", "Link", "Status", "Status date", "Notes", "Resume used",
               "Posting", "Referral asked"]
NETWORK_HEADER = ["Company (as in your list)", "Contact", "Position", "Company on LinkedIn",
                  "LinkedIn profile", "Connected on"]
LOG_HEADER = ["Run at", "Companies scanned", "Feeds failed", "Postings read", "New title matches",
              "Scored by Claude", "Added to dashboard", "Claude tokens", "Notes"]


def pay_text(s) -> str:
    if s.pay_min and s.pay_max and s.pay_min != s.pay_max:
        return f"${s.pay_min:,.0f}–${s.pay_max:,.0f}"
    if s.pay_max or s.pay_min:
        return f"${(s.pay_max or s.pay_min):,.0f}"
    return ""


def job_row(r: Result, today: str) -> list:
    j, s = r.job, r.score
    return [
        j.key, today, j.company, j.title, j.location, s.work_mode, pay_text(s), s.fit,
        s.why, s.gaps, s.angle, "; ".join(s.flags), j.url,
        "", "", "", "", "", "",
    ]


def existing_keys(sheet_id: str, info: dict) -> set[str]:
    values = sheet.get_values(sheet_id, f"{JOBS_TAB}!A2:A", info)
    return {row[0] for row in values if row}


# Cells the scanner fills in on a row Mike logged himself, when it later finds that posting.
FILL_ON_LINK = [("Title", lambda r: r.job.title), ("Location", lambda r: r.job.location),
                ("Work mode", lambda r: r.score.work_mode), ("Pay", lambda r: pay_text(r.score)),
                ("Fit", lambda r: r.score.fit), ("Why it fits", lambda r: r.score.why),
                ("Gaps", lambda r: r.score.gaps), ("Lead with", lambda r: r.score.angle),
                ("Flags", lambda r: "; ".join(r.score.flags))]


def link_logged(sheet_id: str, info: dict, results: list[Result]) -> int:
    """Jobs Mike logged on the dashboard himself have a "manual:" key and his link. When the scanner
    finds one of those postings, it takes over that row (real key, plus the details he left blank)
    instead of adding the job again. Returns how many logged rows were matched."""
    values = sheet.get_values(sheet_id, f"{JOBS_TAB}!A1:Z", info) or []
    if len(values) < 2:
        return 0
    header = [str(h).strip() for h in values[0]]
    col = {name: i for i, name in enumerate(header)}
    if not {"Key", "Company", "Link"} <= col.keys():
        return 0
    cell = lambda row, name: (row[col[name]] if col.get(name, 99) < len(row) else "") or ""
    have = {cell(r, "Key") for r in values[1:]}
    logged = [(n, r) for n, r in enumerate(values[1:], start=2)
              if str(cell(r, "Key")).startswith("manual:") and cell(r, "Link")]
    data, used = [], set()
    for res in results:
        if not logged or res.job.key in have:
            continue
        for n, row in logged:
            if n in used or not linkmatch.same_job(cell(row, "Company"), cell(row, "Link"), res.job.company, res.job.url):
                continue
            used.add(n)
            data.append({"range": f"{JOBS_TAB}!{sheet.col_letter(col['Key'])}{n}", "values": [[res.job.key]]})
            for name, value in FILL_ON_LINK:
                if name in col and not str(cell(row, name)).strip():
                    v = value(res)
                    if v not in ("", None):
                        data.append({"range": f"{JOBS_TAB}!{sheet.col_letter(col[name])}{n}", "values": [[v]]})
            break
    if data:
        sheet.batch_update(sheet_id, data, info)
    return len(used)


def publish_jobs(sheet_id: str, info: dict, results: list[Result], today: str, min_fit: int) -> int:
    """Append jobs that clear the bar. Jobs one of your rules ruled out (travel, fully onsite,
    location) are left off the dashboard; they stay in that run's report in reports/."""
    have = existing_keys(sheet_id, info)
    keep = [r for r in results if r.score.fit >= min_fit and not r.score.dealbreaker and r.job.key not in have]
    keep.sort(key=lambda r: -r.score.fit)
    # Write below the last filled row rather than "append": with a filter on the tab, Sheets'
    # append can insert above the header row, which breaks the dashboard.
    filled = len(sheet.get_values(sheet_id, f"{JOBS_TAB}!A:A", info) or [])
    rows = [job_row(r, today) for r in keep]
    if rows:
        sheet.batch_update(sheet_id, [{"range": f"{JOBS_TAB}!A{max(filled, 1) + 1}", "values": rows}], info)
    return len(keep)


def mark_postings(sheet_id: str, info: dict, closed: set[str], reopened: set[str], today: str) -> int:
    """Write "Closed <date>" in the Posting column for postings that came down; clear it if one returns."""
    if not closed and not reopened:
        return 0
    header = (sheet.get_values(sheet_id, f"{JOBS_TAB}!1:1", info) or [[]])[0]
    if "Posting" not in header:
        return 0
    col = sheet.col_letter(header.index("Posting"))
    keys = sheet.get_values(sheet_id, f"{JOBS_TAB}!A:A", info)
    data, n = [], 0
    for i, row in enumerate(keys):
        key = row[0] if row else ""
        if key in closed:
            data.append({"range": f"{JOBS_TAB}!{col}{i + 1}", "values": [[f"Closed {today}"]]})
            n += 1
        elif key in reopened:
            data.append({"range": f"{JOBS_TAB}!{col}{i + 1}", "values": [[""]]})
    sheet.batch_update(sheet_id, data, info)
    return n


def sync_network(sheet_id: str, info: dict, csv_path: str) -> int:
    """Fill the Network tab from data/network.csv the first time. After that the tab is yours to edit."""
    if not os.path.exists(csv_path):
        return 0
    if sheet.get_values(sheet_id, f"{NETWORK_TAB}!A2:A3", info):
        return 0
    with open(csv_path, encoding="utf-8") as fh:
        rows = list(csv.reader(fh))[1:]
    sheet.append_rows(sheet_id, f"{NETWORK_TAB}!A1", rows, info)
    return len(rows)


def now_new_york() -> str:
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo("America/New_York")).strftime("%Y-%m-%d %H:%M")
    except Exception:
        return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def log_scan(sheet_id: str, info: dict, stats: RunStats, added: int, run_at: str | None = None) -> None:
    failed = ", ".join(f"{c} ({e})" for c, e in stats.feed_errors)
    notes = []
    if stats.first_run:
        notes.append("First run")
    if stats.carried_over:
        notes.append(f"{stats.carried_over} over the scoring cap, scored next run")
    if stats.score_errors:
        notes.append(f"{len(stats.score_errors)} couldn't be scored, retried next run")
    if stats.duplicates:
        notes.append(f"{stats.duplicates} duplicate postings reused a score")
    if stats.closed:
        notes.append(f"{stats.closed} postings closed")
    notes.extend(stats.notes)
    row = [run_at or now_new_york(), stats.companies_scanned, failed or "None", stats.postings_seen,
           stats.new_matches, stats.scored, added, stats.usage or "", "; ".join(notes)]
    sheet.append_rows(sheet_id, f"'{LOG_TAB}'!A1", [row], info)
