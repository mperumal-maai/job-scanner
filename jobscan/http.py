"""Small HTTP helper with timeouts and retries. Tests replace `session` with a fake."""
from __future__ import annotations

import time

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


def _request(method: str, url: str, *, params=None, json_body=None, headers=None,
             timeout: int = 25, retries: int = 2):
    last_exc = None
    for attempt in range(retries + 1):
        try:
            resp = session.request(method, url, params=params, json=json_body,
                                   headers=headers, timeout=timeout)
            if resp.status_code in (429, 500, 502, 503, 504, 529) and attempt < retries:
                time.sleep(1.5 * (attempt + 1))
                continue
            if resp.status_code >= 400:
                raise HttpError(resp.status_code, url, resp.text)
            if resp.status_code == 202 and (getattr(resp, "headers", None) or {}).get("x-amzn-waf-action"):
                raise HttpError(202, url, "blocked by the site's bot protection (AWS WAF challenge)")
            return resp
        except HttpError:
            raise
        except Exception as exc:  # network errors
            last_exc = exc
            if attempt < retries:
                time.sleep(1.5 * (attempt + 1))
                continue
    raise last_exc  # type: ignore[misc]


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
