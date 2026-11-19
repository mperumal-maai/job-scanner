"""Cheap, rule-based filters that run before any posting is sent to Claude."""
from __future__ import annotations

import re

from .models import Job

AMBIGUOUS_LOCATION = re.compile(r"^\s*(\d+\s+locations?|multiple locations?|various locations?|see description)?\s*$", re.I)


def _title_phrases(profile_titles: list[str]) -> list[str]:
    """Turn sheet titles like 'Implementation Specialist or Manager' into phrases to match."""
    phrases = []
    for t in profile_titles:
        t = re.sub(r"\broles?\b", "", t, flags=re.I).strip()
        parts = [p.strip() for p in re.split(r"\bor\b", t, flags=re.I) if p.strip()]
        if not parts:
            continue
        first = parts[0]
        phrases.append(first.lower())
        lead = first.split()[0] if len(first.split()) > 1 else ""
        for extra in parts[1:]:
            phrases.append((f"{lead} {extra}" if lead and len(extra.split()) == 1 else extra).lower())
    return [p for p in phrases if len(p.split()) >= 2 or p in ("pmo", "tpm")]


class TitleFilter:
    def __init__(self, include: list[str], exclude: list[str], profile_titles: list[str] | None = None):
        self.include = [re.compile(p, re.I) for p in include]
        self.exclude = [re.compile(p, re.I) for p in exclude]
        self.phrases = _title_phrases(profile_titles or [])

    def matches(self, title: str) -> bool:
        t = title or ""
        if any(r.search(t) for r in self.exclude):
            return False
        if any(r.search(t) for r in self.include):
            return True
        low = t.lower()
        return any(p in low for p in self.phrases)


US_COUNTRY = {"US", "USA", "U.S.", "U.S.A.", "UNITED STATES", "UNITED STATES OF AMERICA"}
US_ONLY_LOCATION = re.compile(r"^\s*(us|usa|u\.s\.|united states( of america)?|north america)\s*$", re.I)


def _term_regex(terms: list[str]) -> re.Pattern | None:
    """Match whole terms only, so 'india' doesn't match 'Indiana'."""
    parts = []
    for t in terms:
        t = t.lower().strip() if t.strip() else t.lower()
        if not t:
            continue
        pre = r"(?<![a-z0-9])" if t[0].isalnum() else ""
        post = r"(?![a-z0-9])" if t[-1].isalnum() else ""
        parts.append(pre + re.escape(t) + post)
    return re.compile("|".join(parts)) if parts else None


class LocationFilter:
    """Keeps NYC-area postings and US-remote postings. Unclear locations pass so details can decide."""

    def __init__(self, nyc_terms: list[str], non_us_terms: list[str], us_terms: list[str],
                 remote_home_terms: list[str] | None = None):
        self.nyc = _term_regex(nyc_terms)
        self.non_us = _term_regex(non_us_terms)
        self.us = _term_regex(us_terms)
        self.home = _term_regex(remote_home_terms or [])

    def remote_from_home(self, places: list[str]) -> bool:
        """Many big employers' "remote" roles are remote only within certain states. A role counts when
        one of its remote places is anywhere in the US or covers home (the NYC area or a state in
        remote_home_terms)."""
        for p in places:
            text = f" {p} ".lower()
            if US_ONLY_LOCATION.match(p) or self._has(self.nyc, text) or self._has(self.home, text):
                return True
        return False

    @staticmethod
    def _has(rx, text: str) -> bool:
        return bool(rx and rx.search(text))

    def verdict(self, job: Job) -> str:
        """Return 'keep', 'reject' or 'unclear'."""
        loc = f" {job.location or ''} ".lower()
        workplace = (job.workplace or "").lower()
        country = (job.extra.get("country") or "").strip().upper()

        if self._has(self.nyc, loc):
            return "keep"

        is_remote = bool(job.remote) or "remote" in workplace or "remote" in loc
        if is_remote:
            places = job.extra.get("remote_places")
            if places:                      # remote only within certain states (Amazon, Apple, Google)
                return "keep" if self.remote_from_home(places) else "reject"
            if country and country not in US_COUNTRY:
                return "reject"
            if self._has(self.us, loc):
                return "keep"
            if self._has(self.non_us, loc):
                return "reject"
            return "keep"

        if AMBIGUOUS_LOCATION.match(job.location or "") or US_ONLY_LOCATION.match(job.location or ""):
            return "unclear"
        return "reject"
