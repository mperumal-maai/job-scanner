"""Remembers which postings have already been seen so each morning only reports new ones."""
from __future__ import annotations

import json
import os
import re
from datetime import date, timedelta


def title_norm(title: str) -> str:
    """'Program Manager, ERP (Hybrid)' and 'program manager erp hybrid' compare equal."""
    return re.sub(r"[^a-z0-9]+", " ", (title or "").lower()).strip()


class SeenStore:
    def __init__(self, path: str):
        self.path = path
        self.exists = os.path.exists(path)
        self.jobs: dict[str, dict] = {}
        if self.exists:
            with open(path, encoding="utf-8") as fh:
                self.jobs = (json.load(fh) or {}).get("jobs", {})

    def is_new(self, key: str) -> bool:
        return key not in self.jobs

    def mark(self, key: str, company: str, title: str, url: str, today: str, score: dict | None = None):
        entry = self.jobs.get(key)
        if entry is None:
            entry = {"first_seen": today, "company": company, "title": title, "url": url}
            self.jobs[key] = entry
        entry["last_seen"] = today
        if score is not None:
            entry["score"] = score

    def update_presence(self, listed: set[str], complete_prefixes: set[str], close_after: int = 2):
        """Count consecutive scans each remembered posting was missing from a feed that was read in
        full. Returns (newly_closed, reopened) key sets. Feeds that failed or were cut off at their
        cap don't count, so an unreadable or very large board never closes jobs by mistake."""
        closed, reopened = set(), set()
        for key, entry in self.jobs.items():
            missed = int(entry.get("missed") or 0)
            if key in listed:
                if missed >= close_after:
                    reopened.add(key)
                entry["missed"] = 0
            elif key.rsplit(":", 1)[0] + ":" in complete_prefixes:
                entry["missed"] = missed + 1
                if entry["missed"] == close_after:
                    closed.add(key)
        return closed, reopened

    def scored_twin(self, company: str, title_key: str) -> dict | None:
        """A score already given to the same title at the same company (a duplicate posting)."""
        for entry in self.jobs.values():
            if entry.get("score") and entry.get("company", "").lower() == company.lower() \
                    and title_norm(entry.get("title", "")) == title_key:
                return entry["score"]
        return None

    def prune(self, today: str, forget_after_days: int) -> int:
        cutoff = (date.fromisoformat(today) - timedelta(days=forget_after_days)).isoformat()
        stale = [k for k, v in self.jobs.items() if v.get("last_seen", "") < cutoff]
        for k in stale:
            del self.jobs[k]
        return len(stale)

    def save(self) -> None:
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({"version": 1, "jobs": self.jobs}, fh, indent=1, sort_keys=True)
        os.replace(tmp, self.path)
