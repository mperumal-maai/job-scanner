"""Shared test setup: a fake HTTP session that serves fixture files instead of calling the internet."""
from __future__ import annotations

import json
import os
import re
import sys
from urllib.parse import unquote

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIX = os.path.join(ROOT, "tests", "fixtures")
sys.path.insert(0, ROOT)

from jobscan import http  # noqa: E402


def fixture(name: str):
    with open(os.path.join(FIX, name), encoding="utf-8") as fh:
        return json.load(fh) if name.endswith(".json") else fh.read()


class FakeResponse:
    def __init__(self, status: int, body, url: str):
        self.status_code = status
        self._body = body
        self.url = url
        if isinstance(body, bytes):
            self.content, self.text = body, body.decode("latin-1")
        else:
            self.text = body if isinstance(body, str) else json.dumps(body)
            self.content = self.text.encode("utf-8")

    def json(self):
        return json.loads(self.text)


class FakeSession:
    """Routes requests by URL substring. Records every call so tests can assert on them."""

    def __init__(self, routes: list[tuple[str, object]]):
        self.routes = routes
        self.calls: list[dict] = []
        self.headers = {}

    def request(self, method, url, params=None, json=None, headers=None, timeout=None, **_):
        self.calls.append({"method": method, "url": url, "params": params, "json": json, "headers": headers})
        for needle, resp in self.routes:
            if needle in url:
                if callable(resp):
                    resp = resp(method, url, params, json)
                if isinstance(resp, FakeResponse):
                    return resp
                if isinstance(resp, int):
                    return FakeResponse(resp, "error", url)
                return FakeResponse(200, resp, url)
        return FakeResponse(404, "not found", url)

    def post(self, url, data=None, timeout=None, **kw):
        return self.request("POST", url, json=data, timeout=timeout)


def default_routes():
    return [
        ("boards-api.greenhouse.io/v1/boards/acme/jobs/7001", fixture("greenhouse_detail_7001.json")),
        ("boards-api.greenhouse.io/v1/boards/acme/jobs/7004", fixture("greenhouse_detail_7004.json")),
        ("boards-api.greenhouse.io/v1/boards/acme/jobs", fixture("greenhouse_jobs.json")),
        ("boards-api.greenhouse.io/v1/boards/acme", fixture("greenhouse_board.json")),
        ("boards-api.greenhouse.io/v1/boards/brokenco", 500),
        ("api.lever.co/v0/postings/beta", fixture("lever.json")),
        ("api.ashbyhq.com/posting-api/job-board/gamma", fixture("ashby.json")),
        ("api.smartrecruiters.com/v1/companies/AECOM2/postings/744000001", fixture("smartrecruiters_detail.json")),
        ("api.smartrecruiters.com/v1/companies/AECOM2/postings", fixture("smartrecruiters_list.json")),
        ("visa.wd5.myworkdayjobs.com/wday/cxs/visa/Visa/jobs", fixture("workday_list.json")),
        ("visa.wd5.myworkdayjobs.com/wday/cxs/visa/Visa/job/", fixture("workday_detail.json")),
        ("recruitingCEJobRequisitionDetails", fixture("oracle_detail.json")),
        ("recruitingCEJobRequisitions", fixture("oracle_list.json")),
        ("api.anthropic.com/v1/messages", fixture("claude_reply.json")),
    ]


class FakeSheets:
    """In-memory stand-in for the Google Sheets values API (get + append)."""

    def __init__(self):
        from jobscan.sheet_out import JOBS_HEADER, LOG_HEADER, NETWORK_HEADER
        self.tabs = {"Jobs": [list(JOBS_HEADER)], "Network": [list(NETWORK_HEADER)], "Scan log": [list(LOG_HEADER)]}
        self.appends = []
        self.batches = []
        self.fail_appends = False

    @staticmethod
    def _col(letters):
        n = 0
        for ch in letters:
            n = n * 26 + ord(ch) - 64
        return n - 1

    def batch_update(self, method, url, params, body):
        for item in body["data"]:
            tab, _, cell = item["range"].partition("!")
            m = re.fullmatch(r"([A-Z]+)(\d+)", cell)
            row, col = int(m.group(2)) - 1, self._col(m.group(1))
            rows = self.tabs[tab.strip("'")]
            if row >= len(rows):                  # writing new rows below the table (new jobs)
                if self.fail_appends:
                    return FakeResponse(503, "backend error", "batchUpdate")
                assert row == len(rows), "new rows must start right below the last filled row"
                self.appends.append((tab.strip("'"), "batchUpdate?valueInputOption=" + body.get("valueInputOption", ""), item["values"]))
                rows.extend([list(v) for v in item["values"]])
                continue
            target = rows[row]
            while len(target) <= col:
                target.append("")
            target[col] = item["values"][0][0]
        self.batches.append(body["data"])
        return {"totalUpdatedCells": len(body["data"])}

    def __call__(self, method, url, params, body):
        tail = url.split("/values/", 1)[1]
        append = ":append" in tail
        rng = unquote(tail.split(":append")[0].split("?")[0])
        tab, _, cells = rng.partition("!")
        tab = tab.strip("'")
        if append:
            if self.fail_appends:
                return FakeResponse(503, "backend error", url)
            self.appends.append((tab, url, body["values"]))
            self.tabs.setdefault(tab, []).extend(body["values"])
            return {"updates": {"updatedRows": len(body["values"])}}
        m = re.fullmatch(r"([A-Z]*)(\d*)(?::([A-Z]*)(\d*))?", cells or "A1:ZZ")
        c1, r1, c2, r2 = m.groups()
        rows = self.tabs.get(tab, [])
        r1 = int(r1 or 1)
        r2 = int(r2) if r2 else len(rows)
        if not c1:                                   # a whole-row range such as Jobs!1:1
            c1, c2 = "A", "ZZ"
        cols = slice(self._col(c1), self._col(c2 or c1) + 1)
        out = [row[cols] for row in rows[r1 - 1:r2]]
        return {"range": rng, "values": [r for r in out if r]}


_SA_INFO = {}


def service_account_json() -> str:
    if not _SA_INFO:
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption()).decode()
        _SA_INFO.update(client_email="scanner@proj.iam.gserviceaccount.com", private_key=pem, private_key_id="k1")
    return json.dumps(_SA_INFO)


@pytest.fixture
def sheets(fake_http):
    fs = FakeSheets()
    fake_http.routes.insert(0, ("sheets.googleapis.com/v4/spreadsheets/test-sheet/values/", fs))
    fake_http.routes.insert(0, ("sheets.googleapis.com/v4/spreadsheets/test-sheet/values:batchUpdate", fs.batch_update))
    fake_http.routes.insert(0, ("oauth2.googleapis.com/token", {"access_token": "tok", "expires_in": 3600}))
    return fs


@pytest.fixture
def fake_http(monkeypatch):
    session = FakeSession(default_routes())
    monkeypatch.setattr(http, "session", session)
    monkeypatch.setattr(http.time, "sleep", lambda s: None)
    return session


@pytest.fixture
def workspace(tmp_path, monkeypatch, fake_http, sheets):
    """A temporary project folder with the fixture sheet, the real config and a resume."""
    os.makedirs(tmp_path / "profile")
    with open(os.path.join(ROOT, "profile", "resume.md"), encoding="utf-8") as src:
        (tmp_path / "profile" / "resume.md").write_text(src.read(), encoding="utf-8")
    monkeypatch.setenv("JOBSCAN_HOME", str(tmp_path))
    monkeypatch.setenv("SHEET_ID", "test-sheet")
    monkeypatch.setenv("SHEET_COMPANIES_CSV", os.path.join(FIX, "companies.csv"))
    monkeypatch.setenv("SHEET_PROFILE_CSV", os.path.join(FIX, "profile.csv"))
    monkeypatch.setenv("JOBSCAN_TODAY", "2026-11-17")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("GOOGLE_SERVICE_ACCOUNT_JSON", service_account_json())
    from jobscan import sheet
    sheet._token_cache.clear()
    return tmp_path
