"""Reads the company list and search profile from the Google Sheet.

The scanner reaches the sheet with a Google service account (GOOGLE_SERVICE_ACCOUNT_JSON) that the
sheet is shared with as Editor: it reads Companies and Search profile, and writes to Jobs, Network
and Scan log for the dashboard. Read-only fallback for dry runs: a sheet shared as "Anyone with the
link: Viewer" is fetched as CSV. For tests, SHEET_COMPANIES_CSV / SHEET_PROFILE_CSV point at files.
"""
from __future__ import annotations

import base64
import csv
import io
import json
import os
import re
import time
from dataclasses import dataclass, field
from urllib.parse import quote

from . import http
from .models import Company


@dataclass
class Profile:
    titles: list[str] = field(default_factory=list)
    seniority: str = "Any level"
    location: str = ""
    min_salary: int = 0
    max_travel_pct: int = 100
    clearance: str = ""
    strongest_fit: str = ""
    raw: dict = field(default_factory=dict)


def _csv_url(sheet_id: str, tab: str, gid=None) -> str:
    # The export endpoint returns cells exactly as displayed. The gviz endpoint is only a fallback
    # because it guesses a type per column and can blank out cells that don't match that type.
    if gid is not None and str(gid) != "":
        return f"https://docs.google.com/spreadsheets/d/{sheet_id}/export?format=csv&gid={gid}"
    return f"https://docs.google.com/spreadsheets/d/{sheet_id}/gviz/tq?tqx=out:csv&headers=1&sheet={quote(tab)}"


TOKEN_URL = "https://oauth2.googleapis.com/token"
# Sheets to read and write the dashboard tabs; Drive (read-only) to read the baseline resume.
SCOPE = "https://www.googleapis.com/auth/spreadsheets https://www.googleapis.com/auth/drive.readonly"
_token_cache: dict = {}


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def service_account_token(info: dict) -> str:
    """Exchange a service-account key for an access token (JWT bearer flow, RS256)."""
    if _token_cache.get("exp", 0) > time.time() + 60:
        return _token_cache["token"]
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding

    now = int(time.time())
    header = {"alg": "RS256", "typ": "JWT", "kid": info.get("private_key_id", "")}
    claims = {"iss": info["client_email"], "scope": SCOPE, "aud": TOKEN_URL, "iat": now, "exp": now + 3600}
    signing_input = f"{_b64(json.dumps(header).encode())}.{_b64(json.dumps(claims).encode())}"
    key = serialization.load_pem_private_key(info["private_key"].encode(), password=None)
    signature = key.sign(signing_input.encode(), padding.PKCS1v15(), hashes.SHA256())
    assertion = f"{signing_input}.{_b64(signature)}"
    resp = http.session.post(TOKEN_URL, data={
        "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": assertion}, timeout=25)
    if resp.status_code >= 400:
        raise http.HttpError(resp.status_code, TOKEN_URL, resp.text)
    data = resp.json()
    _token_cache.update(token=data["access_token"], exp=now + int(data.get("expires_in", 3600)))
    return data["access_token"]


def _rows_to_dicts(values: list[list[str]]) -> list[dict]:
    if not values:
        return []
    header = [h.strip() for h in values[0]]
    out = []
    for row in values[1:]:
        row = list(row) + [""] * (len(header) - len(row))
        out.append(dict(zip(header, row)))
    return out


API = "https://sheets.googleapis.com/v4/spreadsheets"


def service_account_info() -> dict | None:
    raw = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
    return json.loads(raw) if raw else None


def _auth(info: dict) -> dict:
    return {"Authorization": f"Bearer {service_account_token(info)}"}


def _a1(rng: str) -> str:
    return quote(rng, safe="!:")


def get_values(sheet_id: str, rng: str, info: dict) -> list[list]:
    data = http.get_json(f"{API}/{sheet_id}/values/{_a1(rng)}", headers=_auth(info))
    return data.get("values") or []


def append_rows(sheet_id: str, rng: str, rows: list[list], info: dict) -> None:
    """Append rows after the last row with data. RAW keeps a title like '=Lead' from becoming a formula."""
    if not rows:
        return
    http.post_json(
        f"{API}/{sheet_id}/values/{_a1(rng)}:append?valueInputOption=RAW&insertDataOption=INSERT_ROWS",
        {"values": rows}, headers=_auth(info), timeout=60)


def batch_update(sheet_id: str, data: list[dict], info: dict) -> None:
    """Write several ranges in one call: data = [{"range": "Jobs!R5", "values": [["Closed"]]}, ...]."""
    if not data:
        return
    http.post_json(f"{API}/{sheet_id}/values:batchUpdate", {"valueInputOption": "RAW", "data": data},
                   headers=_auth(info), timeout=60)


def col_letter(index: int) -> str:
    s, i = "", index + 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def _read_api(sheet_id: str, tab: str, info: dict) -> list[dict]:
    return _rows_to_dicts(get_values(sheet_id, tab, info))


def _read_csv(sheet_id: str, tab: str, local_env: str, gid=None) -> list[dict]:
    local = os.environ.get(local_env)
    sa = service_account_info()
    if local:
        with open(local, encoding="utf-8") as fh:
            text = fh.read()
    elif sa:
        return _read_api(sheet_id, tab, sa)
    else:
        text = http.get_text(_csv_url(sheet_id, tab, gid), headers={"Accept": "text/csv"})
        if text.lstrip().startswith("<"):
            raise RuntimeError(
                "The Google Sheet returned a web page instead of CSV. Check that it is shared as "
                "'Anyone with the link: Viewer' and that SHEET_ID is correct."
            )
    return list(csv.DictReader(io.StringIO(text)))


def _get(row: dict, *names: str) -> str:
    lowered = {k.strip().lower(): v for k, v in row.items() if k}
    for n in names:
        v = lowered.get(n.lower())
        if v is not None:
            return v.strip()
    return ""


def load_companies(sheet_id: str, tab: str = "Companies", gid=0) -> list[Company]:
    out = []
    for row in _read_csv(sheet_id, tab, "SHEET_COMPANIES_CSV", gid):
        name = _get(row, "Company")
        if not name:
            continue
        include = _get(row, "Include").lower() not in ("no", "n", "false", "0")
        out.append(Company(
            name=name, url=_get(row, "Careers page URL", "Careers URL"),
            system=_get(row, "Hiring system"), include=include,
            notes=_get(row, "Notes"), feed_check=_get(row, "Feed check"),
        ))
    return out


def _money(text: str) -> int:
    digits = re.sub(r"[^\d.kK]", "", text or "")
    if not digits:
        return 0
    if digits.lower().endswith("k"):
        return int(float(digits[:-1]) * 1000)
    try:
        return int(float(digits))
    except ValueError:
        return 0


def load_profile(sheet_id: str, tab: str = "Search profile", gid=1) -> Profile:
    rows = _read_csv(sheet_id, tab, "SHEET_PROFILE_CSV", gid)
    raw = {_get(r, "Setting"): _get(r, "Value") for r in rows if _get(r, "Setting")}
    p = Profile(raw=raw)
    p.titles = [t.strip() for t in re.split(r"[;\n]", raw.get("Target titles", "")) if t.strip()]
    p.seniority = raw.get("Seniority", p.seniority)
    p.location = raw.get("Location", "")
    p.min_salary = _money(raw.get("Minimum salary", ""))
    m = re.search(r"(\d+)\s*%", raw.get("Travel", ""))
    p.max_travel_pct = int(m.group(1)) if m else 100
    p.clearance = raw.get("Security clearance", "")
    p.strongest_fit = raw.get("Strongest fit", "")
    return p
