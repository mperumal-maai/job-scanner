"""Scores postings against Mike's resume and search profile with Claude, then applies hard rules in code."""
from __future__ import annotations

import json
import re
import threading

from . import http
from .models import Job, Score
from .sheet import Profile
from .textutil import find_salary_range, truncate

API_URL = "https://api.anthropic.com/v1/messages"
API_VERSION = "2023-06-01"

SYSTEM_TEMPLATE = """You screen job postings for one candidate. For each posting, judge how well it fits the candidate and return one JSON object, nothing else.

<search_profile>
{profile}
</search_profile>

<resume>
{resume}
</resume>

Scoring guide for "fit" (integer 1-10). Judge the role itself, not the company's prestige.
- 9-10: The core of the job is what the candidate has done repeatedly: leading ERP or finance-system implementations, billing or revenue systems, program/PMO delivery with vendors and executives, or AI automation of business processes. He would be a top applicant.
- 7-8: Strong overlap with his experience and target titles; one or two gaps a hiring manager would likely accept.
- 5-6: Plausible stretch: right title family but a different domain (e.g. hardware, clinical, construction-heavy) or key requirements he lacks.
- 3-4: Title matches loosely but the work is mostly something else (e.g. engineering hands-on coding, sales quota, field work).
- 1-2: Not a fit.
Do not penalize for seniority; any level is acceptable. Do not penalize missing pay information.

Work arrangement the candidate accepts: hybrid or onsite-flexible roles in the New York City metro area (including Long Island, Westchester, northern New Jersey and southwestern Connecticut), or fully remote roles open to US residents.

Return exactly these keys:
{{
  "fit": <1-10>,
  "why": "<one or two sentences naming the specific overlap with your experience>",
  "gaps": "<the main requirements he may be missing, or empty string>",
  "angle": "<one sentence: what to lead with when applying>",
  "work_mode": "remote" | "hybrid" | "onsite" | "unknown",
  "location_ok": true | false | null,
  "pay_min": <annual USD base salary lower bound as a number, or null>,
  "pay_max": <annual USD base salary upper bound as a number, or null>,
  "travel_pct": <expected travel percentage as a number, or null if not stated>,
  "clearance_at_hire": <true only if an active security clearance is required before starting>
}}
Write "why", "gaps" and "angle" to the candidate directly ("you", "your"), in plain language, one or two short sentences each.
"location_ok" is false only when the posting clearly requires working from somewhere outside what the candidate accepts (for example onsite in Chicago, or remote only for residents of Canada). Use null when unclear.
"""

USER_TEMPLATE = """Company: {company}
Title: {title}
Location (from the job feed): {location}
Workplace type (from the job feed): {workplace}
Pay (from the job feed): {pay}

Job description:
{description}"""


def format_profile(p: Profile) -> str:
    if p.raw:
        return "\n".join(f"- {k}: {v}" for k, v in p.raw.items() if k.lower() != "resume")
    return "\n".join([
        f"- Target titles: {'; '.join(p.titles)}",
        f"- Location: {p.location}",
        f"- Minimum salary: {p.min_salary}",
        f"- Strongest fit: {p.strongest_fit}",
    ])


def _pay_label(job: Job) -> str:
    if job.pay_min or job.pay_max:
        lo = f"${job.pay_min:,.0f}" if job.pay_min else "?"
        hi = f"${job.pay_max:,.0f}" if job.pay_max else "?"
        return f"{lo} - {hi}"
    return job.pay_text or "not listed"


def parse_json_object(text: str) -> dict:
    """Pull the first JSON object out of a model reply, tolerating code fences or stray prose."""
    text = (text or "").strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("no JSON object in reply")
    return json.loads(text[start:end + 1])


def _num(v):
    if v is None or v == "":
        return None
    if isinstance(v, (int, float)):
        return float(v)
    m = re.search(r"[\d,.]+", str(v))
    if not m:
        return None
    try:
        return float(m.group(0).replace(",", ""))
    except ValueError:
        return None


class Usage:
    def __init__(self):
        self.lock = threading.Lock()
        self.calls = 0
        self.input_tokens = 0
        self.output_tokens = 0
        self.cache_read = 0
        self.cache_write = 0
        self.errors = 0

    def add(self, u: dict):
        with self.lock:
            self.calls += 1
            self.input_tokens += int(u.get("input_tokens") or 0)
            self.output_tokens += int(u.get("output_tokens") or 0)
            self.cache_read += int(u.get("cache_read_input_tokens") or 0)
            self.cache_write += int(u.get("cache_creation_input_tokens") or 0)

    def summary(self) -> str:
        total_in = self.input_tokens + self.cache_read + self.cache_write
        return (f"{self.calls} Claude calls, {total_in:,} input tokens "
                f"({self.cache_read:,} from cache), {self.output_tokens:,} output tokens"
                + (f", {self.errors} failed" if self.errors else ""))


class Scorer:
    def __init__(self, api_key: str | None, model: str, profile: Profile, resume: str,
                 description_chars: int = 7000):
        self.api_key = api_key
        self.model = model
        self.profile = profile
        self.description_chars = description_chars
        self.system = SYSTEM_TEMPLATE.format(profile=format_profile(profile), resume=resume.strip())
        self.usage = Usage()

    @property
    def offline(self) -> bool:
        return not self.api_key

    def _ask_claude(self, job: Job) -> dict:
        user = USER_TEMPLATE.format(
            company=job.company, title=job.title, location=job.location or "not listed",
            workplace=job.workplace or ("remote" if job.remote else "not listed"),
            pay=_pay_label(job),
            description=truncate(job.description or "(no description available)", self.description_chars),
        )
        body = {
            "model": self.model,
            "max_tokens": 700,
            "system": [{"type": "text", "text": self.system, "cache_control": {"type": "ephemeral"}}],
            "messages": [{"role": "user", "content": user}],
        }
        headers = {"x-api-key": self.api_key, "anthropic-version": API_VERSION}
        last_err = None
        for _ in range(2):  # one retry if the reply isn't valid JSON
            data = http.post_json(API_URL, body, headers=headers, timeout=90, retries=4)
            self.usage.add(data.get("usage") or {})
            text = "".join(b.get("text", "") for b in data.get("content") or [] if b.get("type") == "text")
            try:
                return parse_json_object(text)
            except (ValueError, json.JSONDecodeError) as exc:
                last_err = exc
        raise ValueError(f"Claude reply was not valid JSON: {last_err}")

    def _offline_estimate(self, job: Job) -> dict:
        """Keyword estimate used only when no API key is set (dry runs and tests)."""
        text = f"{job.title} {job.description}".lower()
        keywords = ["erp", "netsuite", "dynamics", "workday", "finance", "billing", "revenue",
                    "implementation", "integration", "uat", "release", "vendor", "stakeholder",
                    "ai", "automation", "pmo", "program", "sox"]
        hits = sum(1 for k in keywords if re.search(rf"\b{k}\b", text))
        lo, hi = find_salary_range(job.description)
        m = re.search(r"(\d{1,3})\s*%\s*(?:of the time\s*)?travel|travel[^.\n]{0,40}?(\d{1,3})\s*%", text)
        travel = float(m.group(1) or m.group(2)) if m else None
        return {
            "fit": max(1, min(10, 3 + hits // 2)),
            "why": f"Offline keyword estimate: {hits} resume keywords found.",
            "gaps": "", "angle": "",
            "work_mode": job.workplace or ("remote" if job.remote else "unknown"),
            "location_ok": None, "pay_min": lo, "pay_max": hi, "travel_pct": travel,
            "clearance_at_hire": bool(re.search(r"active (secret|top secret|ts/sci) clearance", text)),
        }

    def score(self, job: Job) -> Score:
        raw = self._offline_estimate(job) if self.offline else self._ask_claude(job)
        return apply_rules(job, raw, self.profile, offline=self.offline)


def apply_rules(job: Job, raw: dict, profile: Profile, offline: bool = False) -> Score:
    """Turn the model's judgment into a final score. The hard rules live here, not in the prompt."""
    try:
        fit = int(round(float(raw.get("fit") or 1)))
    except (TypeError, ValueError):
        fit = 1
    fit = max(1, min(10, fit))
    flags: list[str] = []
    dealbreaker = ""

    # Pay: feed data wins, then the model's reading, then a regex over the description.
    pay_min, pay_max = job.pay_min, job.pay_max
    if pay_min is None and pay_max is None:
        pay_min, pay_max = _num(raw.get("pay_min")), _num(raw.get("pay_max"))
    if pay_min is None and pay_max is None:
        pay_min, pay_max = find_salary_range(job.description)
    for v in (pay_min, pay_max):
        if v is not None and v < 1000:   # hourly figures slipped through
            pay_min = pay_max = None
            break
    top = pay_max or pay_min
    if profile.min_salary and top and top < profile.min_salary:
        fit = max(1, fit - 2)
        flags.append(f"Pay tops out at ${top:,.0f}, below your ${profile.min_salary:,.0f} floor")

    work_mode = str(raw.get("work_mode") or "unknown").lower()
    if work_mode not in ("remote", "hybrid", "onsite", "unknown"):
        work_mode = "unknown"

    travel = _num(raw.get("travel_pct"))
    travel_over = travel is not None and travel > profile.max_travel_pct
    if travel_over:
        dealbreaker = f"Travel about {travel:.0f}% (your limit is {profile.max_travel_pct}%)"

    if raw.get("location_ok") is False and not dealbreaker:
        dealbreaker = f"Location doesn't fit: {job.location or 'see posting'}"
    if work_mode == "onsite" and not dealbreaker:
        dealbreaker = "Fully onsite (you asked for hybrid NYC or remote US)"

    clearance = bool(raw.get("clearance_at_hire"))
    if clearance:
        flags.append("Needs an active security clearance at hire")
    if offline:
        flags.append("Offline estimate, not scored by Claude")
    if job.extra.get("short_description"):
        flags.append("Scored from a short summary (the full posting can't be read); check it before trusting the fit")

    return Score(
        fit=fit, why=str(raw.get("why") or ""), gaps=str(raw.get("gaps") or ""),
        angle=str(raw.get("angle") or ""), work_mode=work_mode,
        pay_min=pay_min, pay_max=pay_max, travel_over_40=travel_over,
        clearance_at_hire=clearance, dealbreaker=dealbreaker, flags=flags,
    )


def priority(job: Job, profile: Profile) -> int:
    """Cheap pre-score used to decide which postings get scored first when a run hits its cap."""
    text = f"{job.title} {job.description}".lower()
    words = re.findall(r"[a-z0-9+&]+", (profile.strongest_fit or "").lower())
    important = {w for w in words if len(w) > 3} | {"erp", "pmo", "uat"}
    score = sum(2 for t in profile.titles if t.lower() in job.title.lower())
    score += sum(1 for w in important if w in text)
    return score
