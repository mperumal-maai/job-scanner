"""The HTTP helper's handling of busy sites (HTTP 429)."""
from conftest import FakeResponse

from jobscan import http


class Busy(FakeResponse):
    def __init__(self, url, retry_after=None):
        super().__init__(429, "slow down", url)
        self.headers = {"Retry-After": retry_after} if retry_after else {}


import pytest


@pytest.fixture(autouse=True)
def fresh_state():
    http._refused.clear()
    yield
    http._refused.clear()


def test_429_waits_and_retries_then_succeeds(fake_http, monkeypatch):
    waits = []
    monkeypatch.setattr(http.time, "sleep", lambda s: waits.append(s))
    answers = iter([Busy("u", "7"), Busy("u"), {"ok": True}])
    fake_http.routes.insert(0, ("example.com/busy", lambda m, u, p, b: next(answers)))
    assert http.get_json("https://example.com/busy") == {"ok": True}
    assert waits[:2] == [7.0, 15.0]          # the site's Retry-After first, then 15 s


def test_a_site_that_keeps_refusing_is_skipped_for_the_rest_of_the_run(fake_http):
    fake_http.routes.insert(0, ("visa.wd5.myworkdayjobs.com", lambda m, u, p, b: Busy(u)))
    fake_http.routes.insert(0, ("cisco.wd5.myworkdayjobs.com", {"total": 3}))
    with pytest.raises(http.HttpError) as e:
        http.post_json("https://visa.wd5.myworkdayjobs.com/wday/cxs/visa/Visa/jobs", {})
    assert e.value.status == 429
    tries = len([c for c in fake_http.calls if "visa." in c["url"]])
    assert tries == 1 + http.RATE_LIMIT_RETRIES
    # later requests to the same site fail at once, without asking it again
    with pytest.raises(http.HttpError):
        http.get_json("https://visa.wd5.myworkdayjobs.com/wday/cxs/visa/Visa/job/x")
    assert len([c for c in fake_http.calls if "visa." in c["url"]]) == tries
    # other Workday sites carry on
    assert http.post_json("https://cisco.wd5.myworkdayjobs.com/wday/cxs/cisco/Cisco/jobs", {}) == {"total": 3}


def test_workday_requests_share_one_slow_lane(fake_http, monkeypatch):
    lane = http._lane_for("https://cisco.wd5.myworkdayjobs.com/wday/cxs/cisco/Cisco_Careers/jobs")
    assert lane is http._lane_for("https://wd1.myworkdaysite.com/recruiting/wf/WellsFargoJobs")
    assert http._lane_for("https://boards-api.greenhouse.io/v1/boards/acme/jobs") is None
    gap = lane.gap
    answers = iter([Busy("u"), {"total": 0}])
    fake_http.routes.insert(0, ("visa.wd5.myworkdayjobs.com", lambda m, u, p, b: next(answers)))
    http.post_json("https://visa.wd5.myworkdayjobs.com/wday/cxs/visa/Visa/jobs", {})
    # the 429 doubled the gap for every Workday site; the answer that followed eased it a little
    assert lane.gap == max(lane.base_gap, min(gap * 2, lane.max_gap) * 0.9)
    lane.gap = gap


def test_other_server_errors_still_retry_briefly(fake_http):
    answers = iter([FakeResponse(503, "down", "u"), {"ok": 1}])
    fake_http.routes.insert(0, ("example.com/flaky", lambda m, u, p, b: next(answers)))
    assert http.get_json("https://example.com/flaky") == {"ok": 1}


def test_workday_give_up_is_per_company():
    from jobscan import http
    a = "https://wd1.myworkdayjobs.com/wday/cxs/accenture/AccentureCareers/jobs"
    b = "https://wd1.myworkdayjobs.com/wday/cxs/cisco/Cisco_Careers/jobs"
    http._give_up_on(http._site_key(a))
    assert http._skipping(http._site_key(a))
    assert not http._skipping(http._site_key(b))
    assert http._site_key("https://api.lever.co/v0/postings/x") == "api.lever.co"


def test_second_pass_retries_only_rate_limited():
    from jobscan import main
    tries = {"a": 0, "b": 0}
    def fn(name):
        tries[name] += 1
        return (name, "429" if name == "a" and tries[name] == 1 else "")
    out = main.run_with_second_pass(["a", "b"], fn, lambda r: r[1] == "429",
                                    {"rate_limit_pause": 0, "rate_limit_gap": 0, "fetch_workers": 2})
    assert out == [("a", ""), ("b", "")] and tries == {"a": 2, "b": 1}


def test_workday_stops_at_old_postings(monkeypatch):
    from jobscan.sources import workday
    pages = []
    def fake_post(url, body):
        pages.append(body["offset"])
        age = "Posted Today" if body["offset"] == 0 else "Posted 30+ Days Ago"
        return {"total": 200, "jobPostings": [{"externalPath": f"/job/x_{body['offset'] + i}", "title": "PM",
                                               "postedOn": age} for i in range(20)]}
    monkeypatch.setattr(workday.http, "post_json", fake_post)
    b = workday.parse_board("https://acme.wd1.myworkdayjobs.com/Careers")
    monkeypatch.setattr(workday, "RECENT_DAYS", 7)
    out = workday.list_jobs("Acme", b)
    assert pages == [0, 20] and out.truncated          # stopped after the first all-old page
    pages.clear(); monkeypatch.setattr(workday, "RECENT_DAYS", None)
    out = workday.list_jobs("Acme", b)
    assert len(pages) == 10 and not out.truncated      # first run reads the whole board
