"""Builds the Markdown report of each run (kept in reports/ as a history next to the dashboard)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field

from .models import Job, Score


@dataclass
class RunStats:
    date: str
    companies_total: int = 0
    companies_scanned: int = 0
    via_discovery: int = 0
    not_scanned: list = field(default_factory=list)      # [(company, reason)]
    feed_errors: list = field(default_factory=list)      # [(company, error)]
    postings_seen: int = 0
    title_matches: int = 0
    new_matches: int = 0
    scored: int = 0
    carried_over: int = 0
    score_errors: list = field(default_factory=list)     # [(company, title, error)]
    usage: str = ""
    first_run: bool = False
    mode: str = "run"
    duplicates: int = 0
    closed: int = 0
    notes: list = field(default_factory=list)


@dataclass
class Result:
    job: Job
    score: Score


def bucket(results: list[Result], min_fit: int, strong: int):
    ok = [r for r in results if not r.score.dealbreaker]
    strong_list = sorted([r for r in ok if r.score.fit >= strong], key=lambda r: -r.score.fit)
    good = sorted([r for r in ok if min_fit <= r.score.fit < strong], key=lambda r: -r.score.fit)
    near = sorted([r for r in results if r.score.dealbreaker and r.score.fit >= min_fit],
                  key=lambda r: -r.score.fit)
    return strong_list, good, near


def _pay(s: Score) -> str:
    if s.pay_min and s.pay_max and s.pay_min != s.pay_max:
        return f"${s.pay_min:,.0f}–${s.pay_max:,.0f}"
    if s.pay_max or s.pay_min:
        return f"${(s.pay_max or s.pay_min):,.0f}"
    return "Pay not listed"


def subject(stats: RunStats, strong: list, good: list) -> str:
    label = "Job scan" if not stats.first_run else "Job scan (first run)"
    if not strong and not good:
        return f"{label} {stats.date}: no new matches"
    return f"{label} {stats.date}: {len(strong)} strong, {len(good)} good"


# ---------- Markdown ----------

def _md_item(r: Result) -> str:
    j, s = r.job, r.score
    lines = [f"### [{j.title}]({j.url}) — {j.company}",
             f"**Fit {s.fit}/10** · {j.location or 'Location not listed'} · {s.work_mode.title()} · {_pay(s)}"]
    if s.dealbreaker:
        lines.append(f"- Skipped because: {s.dealbreaker}")
    if s.why:
        lines.append(f"- Why: {s.why}")
    if s.gaps:
        lines.append(f"- Gaps: {s.gaps}")
    if s.angle:
        lines.append(f"- Lead with: {s.angle}")
    for f in s.flags:
        lines.append(f"- Note: {f}")
    return "\n".join(lines)


def _footer_lines(stats: RunStats) -> list[str]:
    lines = [
        f"- Companies scanned: {stats.companies_scanned} of {stats.companies_total}"
        + (f" ({stats.via_discovery} through feeds found by discovery)" if stats.via_discovery else ""),
        f"- Postings read: {stats.postings_seen:,}; title matches: {stats.title_matches:,}; "
        f"new since last run: {stats.new_matches:,}; scored: {stats.scored:,}",
    ]
    if stats.carried_over:
        lines.append(f"- {stats.carried_over} new postings were over today's scoring cap and will be scored tomorrow")
    if stats.usage:
        lines.append(f"- Claude usage: {stats.usage}")
    if stats.feed_errors:
        names = ", ".join(f"{c} ({e})" for c, e in stats.feed_errors[:25])
        more = f" and {len(stats.feed_errors) - 25} more" if len(stats.feed_errors) > 25 else ""
        lines.append(f"- Feeds that failed today: {names}{more}")
    if stats.score_errors:
        lines.append(f"- Postings that couldn't be scored (retried tomorrow): {len(stats.score_errors)}")
    if stats.not_scanned:
        lines.append(f"- Not scanned (no readable job feed yet): {len(stats.not_scanned)} companies — "
                     "see the discovery report for the list")
    return lines


def to_markdown(stats: RunStats, results: list[Result], min_fit: int, strong_fit: int) -> str:
    strong, good, near = bucket(results, min_fit, strong_fit)
    out = [f"# {subject(stats, strong, good)}", ""]
    if stats.first_run:
        out += ["_First run: this covers postings that are open right now. "
                "From tomorrow on, only postings that are new since the previous run appear._", ""]
    for title, items in ((f"Strong matches ({strong_fit}+)", strong),
                         (f"Good matches ({min_fit}–{strong_fit - 1})", good),
                         ("Near misses (good fit, but one of your rules ruled them out)", near)):
        if not items:
            continue
        out += [f"## {title}", ""]
        for r in items:
            out += [_md_item(r), ""]
    if not (strong or good or near):
        out += ["No new postings met your bar today.", ""]
    out += ["## Run summary", ""] + _footer_lines(stats)
    return "\n".join(out) + "\n"


# ---------- Output ----------

def save_report(path: str, markdown: str) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(markdown)
