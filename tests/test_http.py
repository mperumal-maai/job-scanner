"""The HTTP helper's handling of busy sites (HTTP 429)."""
from conftest import FakeResponse

from jobscan import http


class Busy(FakeResponse):
    def __init__(self, url, retry_after=None):
        super().__init__(429, "slow down", url)
        self.headers = {"Retry-After": retry_after} if retry_after else {}


def test_429_waits_and_retries_then_succeeds(fake_http, monkeypatch):
    waits = []
    monkeypatch.setattr(http.time, "sleep", lambda s: waits.append(s))
    answers = iter([Busy("u", "7"), Busy("u"), {"ok": True}])
    fake_http.routes.insert(0, ("example.com/busy", lambda m, u, p, b: next(answers)))
    assert http.get_json("https://example.com/busy") == {"ok": True}
    assert waits[:2] == [7.0, 10.0]          # Retry-After first, then 5 s doubled for the 2nd try


def test_429_gives_up_after_several_tries(fake_http):
    fake_http.routes.insert(0, ("example.com/always", lambda m, u, p, b: Busy(u)))
    try:
        http.get_json("https://example.com/always")
        raise AssertionError("expected HttpError")
    except http.HttpError as e:
        assert e.status == 429
    assert len([c for c in fake_http.calls if "always" in c["url"]]) == 1 + http.RATE_LIMIT_RETRIES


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
