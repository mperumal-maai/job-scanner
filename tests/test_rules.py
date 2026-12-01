import json
import os

from conftest import FIX, ROOT

from jobscan import sheet
from jobscan.filters import LocationFilter, TitleFilter
from jobscan.models import Job
from jobscan.scoring import apply_rules, parse_json_object
from jobscan.state import SeenStore
from jobscan.textutil import find_salary_range, html_to_text

CFG = json.load(open(os.path.join(ROOT, "config.json")))


def profile():
    os.environ["SHEET_PROFILE_CSV"] = os.path.join(FIX, "profile.csv")
    try:
        return sheet.load_profile("x")
    finally:
        del os.environ["SHEET_PROFILE_CSV"]


def test_profile_from_sheet():
    p = profile()
    assert p.min_salary == 180000 and p.max_travel_pct == 40
    assert "Technical Program Manager" in p.titles and "Implementation Specialist or Manager" in p.titles


def test_companies_from_sheet(monkeypatch):
    monkeypatch.setenv("SHEET_COMPANIES_CSV", os.path.join(FIX, "companies.csv"))
    cs = sheet.load_companies("x")
    assert len(cs) == 10
    assert next(c for c in cs if c.name == "Confluent").include is False


def test_title_filter():
    tf = TitleFilter(CFG["title_include"], CFG["title_exclude"], profile().titles)
    yes = ["Senior Program Manager, Finance Systems", "Technical Program Manager II", "PMO Lead",
           "Implementation Specialist", "Implementation Manager, Payments", "Integration Lead - ERP",
           "Test Manager", "Release Manager", "Director, Program Management", "Internal Tools Program Manager"]
    no = ["Software Engineer", "Program Manager Intern", "Construction Project Manager",
          "Electrical Project Manager", "Account Executive", "Summer 2027 Project Management Co-op"]
    assert all(tf.matches(t) for t in yes), [t for t in yes if not tf.matches(t)]
    assert not any(tf.matches(t) for t in no), [t for t in no if tf.matches(t)]


def test_location_filter():
    lf = LocationFilter(CFG["nyc_area_terms"], CFG["non_us_terms"], CFG["us_terms"])

    def v(loc, remote=None, workplace="", country=""):
        j = Job("X", "greenhouse", "b", "1", "PM", location=loc, remote=remote, workplace=workplace)
        j.extra["country"] = country
        return lf.verdict(j)

    assert v("New York, NY") == "keep"
    assert v("Melville, NY") == "keep"
    assert v("Jersey City, NJ") == "reject"                    # west of NYC: too far from Long Island
    assert v("Jersey City, NJ; Remote") == "keep"              # remote with a Jersey City office is fine
    assert v("Chicago, IL") == "reject"
    assert v("Remote - US") == "keep"
    assert v("Remote - Indiana") == "keep"          # 'india' must not match Indiana
    assert v("Remote, New Mexico") == "keep"        # 'mexico' must not reject New Mexico
    assert v("Remote - India") == "reject"
    assert v("Remote", remote=True, country="CA") == "reject"
    assert v("Berlin", remote=True, country="Germany") == "reject"
    assert v("2 Locations") == "unclear"
    assert v("United States") == "unclear"


def test_rules_pay_floor_travel_onsite_clearance():
    p = profile()
    j = Job("X", "greenhouse", "b", "1", "Program Manager", pay_min=140000, pay_max=165000)
    s = apply_rules(j, {"fit": 8, "work_mode": "hybrid"}, p)
    assert s.fit == 6 and any("below" in f for f in s.flags) and not s.dealbreaker

    s = apply_rules(Job("X", "g", "b", "2", "PM"), {"fit": 9, "travel_pct": 60, "work_mode": "remote"}, p)
    assert s.travel_over_40 and "Travel" in s.dealbreaker

    s = apply_rules(Job("X", "g", "b", "3", "PM"), {"fit": 9, "travel_pct": 40, "work_mode": "remote"}, p)
    assert not s.dealbreaker                        # exactly 40% is allowed

    s = apply_rules(Job("X", "g", "b", "4", "PM"), {"fit": 8, "work_mode": "onsite"}, p)
    assert "onsite" in s.dealbreaker.lower()

    s = apply_rules(Job("X", "g", "b", "5", "PM"), {"fit": 8, "clearance_at_hire": True}, p)
    assert not s.dealbreaker and any("clearance" in f for f in s.flags)

    s = apply_rules(Job("X", "g", "b", "6", "PM"), {"fit": 8, "location_ok": False}, p)
    assert "Location" in s.dealbreaker

    # No pay listed: no penalty.
    s = apply_rules(Job("X", "g", "b", "7", "PM"), {"fit": 7}, p)
    assert s.fit == 7 and not s.flags

    # Pay from the description when the feed and model don't have it.
    j = Job("X", "g", "b", "8", "PM", description="The base salary range is $120,000 - $150,000.")
    s = apply_rules(j, {"fit": 7}, p)
    assert (s.pay_min, s.pay_max) == (120000, 150000) and s.fit == 5


def test_parse_json_object_tolerates_fences():
    assert parse_json_object('```json\n{"fit": 7}\n```')["fit"] == 7
    assert parse_json_object('Here you go: {"fit": 3, "why": "x"} thanks')["fit"] == 3


def test_text_helpers():
    assert html_to_text("&lt;p&gt;Hello &amp;amp; bye&lt;/p&gt;") == "Hello & bye"
    assert find_salary_range("Pay: $175K - $210K per year") == (175000, 210000)
    assert find_salary_range("$45/hour") == (None, None)


def test_seen_store(tmp_path):
    p = str(tmp_path / "seen.json")
    s = SeenStore(p)
    assert not s.exists and s.is_new("a")
    s.mark("a", "Co", "PM", "u", "2026-09-01")
    s.mark("b", "Co", "PM", "u", "2026-11-17")
    assert s.prune("2026-11-17", 60) == 1
    s.save()
    s2 = SeenStore(p)
    assert s2.exists and not s2.is_new("b") and s2.is_new("a")


def test_short_summary_scores_are_flagged():
    from jobscan.models import Job
    from jobscan.scoring import apply_rules
    from jobscan.sheet import Profile
    job = Job(company="IBM", source="ibm", board="us", job_id="1", title="Program Manager", location="New York, US")
    job.extra["short_description"] = True
    s = apply_rules(job, {"fit": 8, "work_mode": "hybrid"}, Profile())
    assert any("short summary" in f for f in s.flags) and s.fit == 8
