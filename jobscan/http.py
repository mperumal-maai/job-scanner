"""Small HTTP helper with timeouts and retries. Tests replace `session` with a fake."""
from __future__ import annotations

import re
import threading
import time
from urllib.parse import urlparse

import requests

USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/130.0 Safari/537.36 job-scanner/1.0"
)

session = requests.Session()
session.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json, text/html;q=0.9, */*;q=0.8"})


class HttpError(Exception):
    def __init__(self, status: int, url: str, body: str = ""):
        super().__init__(f"HTTP {status} for {url}")
        self.status = status
        self.url = url
        self.body = body[:300]


class _Lane:
    """Requests to one group of hosts, one at a time with a gap between them. When a host answers
    "too many requests" (HTTP 429) the gap doubles, up to max_gap; each answer that gets through
    shrinks it a little, back toward the starting gap."""

    def __init__(self, gap: float, max_gap: float = 1.5):
        self.base_gap = self.gap = gap
        self.max_gap = max_gap
        self.lock = threading.Lock()
        self.next_at = 0.0

    def wait(self) -> None:
        with self.lock:                      # held while waiting, so requests go out one at a time
            delay = self.next_at - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            self.next_at = time.monotonic() + self.gap

    def slow_down(self) -> None:
        with self.lock:
            self.gap = min(self.gap * 2, self.max_gap)

    def ok(self) -> None:
        with self.lock:
            self.gap = max(self.base_gap, self.gap * 0.9)


# Workday serves every company's career site from shared servers, which turn away bursts from one
# address. All Workday requests share one lane, about two a second at most.
LANES: list[tuple[re.Pattern, _Lane]] = [
    (re.compile(r"(^|\.)myworkday(jobs|site)\.com$"), _Lane(0.5)),
]
RATE_LIMIT_RETRIES = 2        # extra tries after a 429 (waits of about 5 s, then 15 s)
GIVE_UP_MINUTES = 30          # a host that still says 429 after those tries is skipped this long
_refused: dict[str, float] = {}
_refused_lock = threading.Lock()


def _lane_for(url: str) -> _Lane | None:
    host = (urlparse(url).hostname or "").lower()
    return next((lane for rx, lane in LANES if rx.search(host)), None)


def _retry_after(resp, attempt: int) -> float:
    """How long to wait after a 429: the site's Retry-After when it gives one (up to 30 s),
    else 5 s, then 15 s."""
    value = str((getattr(resp, "headers", None) or {}).get("Retry-After") or "").strip()
    if value.isdigit():
        return min(float(value), 30.0)
    return 5.0 * (3 ** attempt)


def _host(url: str) -> str:
    return (urlparse(url).hostname or "").lower()


def _site_key(url: str) -> str:
    """What a give-up applies to. Workday shares a few hosts across thousands of companies,
    so one company's refusals must not skip the others on the same host: key by tenant."""
    u = urlparse(url)
    host = (u.hostname or "").lower()
    if "myworkday" in host:
        parts = [x for x in u.path.split("/") if x]
        tenant = parts[2] if len(parts) > 2 and parts[:2] == ["wday", "cxs"] else (parts[0] if parts else "")
        return f"{host}/{tenant.lower()}"
    return host


def _skipping(host: str) -> bool:
    with _refused_lock:
        until = _refused.get(host)
        if until and time.monotonic() < until:
            return True
        _refused.pop(host, None)
        return False


def _give_up_on(host: str) -> None:
    with _refused_lock:
        _refused[host] = time.monotonic() + GIVE_UP_MINUTES * 60


def _request(method: str, url: str, *, params=None, json_body=None, headers=None,
             timeout: int = 25, retries: int = 2):
    lane = _lane_for(url)
    host = _site_key(url)
    if _skipping(host):                 # this site refused repeatedly a moment ago: don't queue behind it
        raise HttpError(429, url, "skipped: the site kept refusing requests earlier in this run")
    last_exc = None
    attempt = 0
    while True:
        if lane:
            lane.wait()
        try:
            resp = session.request(method, url, params=params, json=json_body,
                                   headers=headers, timeout=timeout)
            if resp.status_code == 429:
                if lane:
                    lane.slow_down()
                if attempt < RATE_LIMIT_RETRIES:
                    time.sleep(_retry_after(resp, attempt))
                    attempt += 1
                    continue
                _give_up_on(host)
            if resp.status_code in (500, 502, 503, 504, 529) and attempt < retries:
                time.sleep(1.5 * (attempt + 1))
                attempt += 1
                continue
            if resp.status_code >= 400:
                raise HttpError(resp.status_code, url, resp.text)
            if resp.status_code == 202 and (getattr(resp, "headers", None) or {}).get("x-amzn-waf-action"):
                raise HttpError(202, url, "blocked by the site's bot protection (AWS WAF challenge)")
            if lane:
                lane.ok()
            return resp
        except HttpError:
            raise
        except Exception as exc:  # network errors
            last_exc = exc
            if attempt < retries:
                time.sleep(1.5 * (attempt + 1))
                attempt += 1
                continue
            raise last_exc


def get_json(url: str, params=None, headers=None, timeout: int = 25):
    return _request("GET", url, params=params, headers=headers, timeout=timeout).json()


def post_json(url: str, body: dict, headers=None, timeout: int = 25, retries: int = 2):
    h = {"Content-Type": "application/json", "Accept": "application/json"}
    if headers:
        h.update(headers)
    return _request("POST", url, json_body=body, headers=h, timeout=timeout, retries=retries).json()


def get_text(url: str, params=None, headers=None, timeout: int = 25) -> str:
    return _request("GET", url, params=params, headers=headers, timeout=timeout).text


def get_page(url: str, timeout: int = 20) -> tuple[str, str]:
    """Fetch an HTML page, following redirects. Returns (final_url, html)."""
    resp = _request("GET", url, headers={"Accept": "text/html,application/xhtml+xml"}, timeout=timeout, retries=1)
    return str(getattr(resp, "url", url) or url), resp.text


def get_bytes(url: str, params=None, headers=None, timeout: int = 30) -> bytes:
    return _request("GET", url, params=params, headers=headers, timeout=timeout).content
