from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class Company:
    name: str
    url: str
    system: str
    include: bool = True
    notes: str = ""
    feed_check: str = ""


@dataclass
class Job:
    company: str
    source: str            # greenhouse, lever, ashby, smartrecruiters, workday, oracle
    board: str             # board token / tenant identifier
    job_id: str
    title: str
    location: str = ""
    url: str = ""
    remote: Optional[bool] = None
    workplace: str = ""    # remote / hybrid / onsite as reported by the feed, if any
    posted: str = ""
    description: str = ""
    pay_min: Optional[float] = None
    pay_max: Optional[float] = None
    pay_text: str = ""
    extra: dict = field(default_factory=dict)  # adapter-specific data needed to fetch details

    @property
    def key(self) -> str:
        return f"{self.source}:{self.board}:{self.job_id}"


@dataclass
class Score:
    fit: int
    why: str = ""
    gaps: str = ""
    angle: str = ""
    work_mode: str = "unknown"
    pay_min: Optional[float] = None
    pay_max: Optional[float] = None
    travel_over_40: bool = False
    clearance_at_hire: bool = False
    dealbreaker: str = ""
    flags: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "fit": self.fit, "why": self.why, "gaps": self.gaps, "angle": self.angle,
            "work_mode": self.work_mode, "pay_min": self.pay_min, "pay_max": self.pay_max,
            "travel_over_40": self.travel_over_40, "clearance_at_hire": self.clearance_at_hire,
            "dealbreaker": self.dealbreaker, "flags": self.flags,
        }


class JobList(list):
    """A reader's result. `truncated` is True when a search stopped at its size limit, so postings
    missing from this read may still be open (the scanner then won't mark anything closed)."""

    def __init__(self, jobs=(), truncated: bool = False):
        super().__init__(jobs)
        self.truncated = truncated
