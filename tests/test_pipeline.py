"""End-to-end runs against fixture feeds and an in-memory sheet: nothing here touches the internet."""
import json
import os

import pytest
from jobscan import discover, main, sheet


def jobs_rows(sheets):
    header, *rows = sheets.tabs["Jobs"]
    return [dict(zip(header, r)) for r in rows]


def test_first_run_scores_with_claude_and_fills_dashboard(workspace, fake_http, sheets, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    (workspace / "data").mkdir()
    (workspace / "data" / "network.csv").write_text(
        "Company (as in your list),Contact,Position,Company on LinkedIn,LinkedIn profile,Connected on\n"
        "Acme Corp,Jane Doe,Director of Finance,Acme,https://www.linkedin.com/in/janedoe,01 Jan 2024\n")
    assert main.main(["run"]) == 0

    claude_calls = [c for c in fake_http.calls if "api.anthropic.com" in c["url"]]
    # Kept: NYC hybrid GH job, Lever remote-US, Ashby NYC, SmartRecruiters NYC, Workday (2 Locations -> NYC),
    # Oracle Jersey City, and the GH remote-US field-ops job. Dropped: London, Toronto, Berlin, Austin,
    # construction PM, non-PM titles.
    assert len(claude_calls) == 7
    body = claude_calls[0]["json"]
    assert body["model"] == "claude-haiku-5-5"
    assert body["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert "Dynamics 365" in body["system"][0]["text"]               # resume is in the prompt
    assert "Westbury" not in body["system"][0]["text"]               # contact details are not
    assert claude_calls[0]["headers"]["x-api-key"] == "test-key"

    rows = jobs_rows(sheets)
    assert len(rows) == 7                                            # every reply scored 9
    first = next(r for r in rows if r["Key"] == "greenhouse:acme:7001")
    assert first["Company"] == "Acme Corp" and first["Fit"] == 9 and first["Found"] == "2026-11-17"
    assert first["Pay"] == "$190,000–$230,000" and first["Link"].endswith("/jobs/7001")
    assert first["Status"] == ""
    jobs_append = next(a for a in sheets.appends if a[0] == "Jobs")
    assert "valueInputOption=RAW" in jobs_append[1]                 # titles are never parsed as formulas
    assert len(sheets.tabs["Jobs"][0]) == len(sheets.tabs["Jobs"][1]) == 19   # rows line up with the header

    assert sheets.tabs["Network"][1][:2] == ["Acme Corp", "Jane Doe"]
    log_row = dict(zip(sheets.tabs["Scan log"][0], sheets.tabs["Scan log"][1]))
    assert log_row["Added to dashboard"] == 7 and "Broken Co (HTTP 500)" in log_row["Feeds failed"]
    assert log_row["Notes"].startswith("First run")

    seen = json.load(open(workspace / "data" / "seen.json"))["jobs"]
    assert "greenhouse:acme:7003" in seen and "score" not in seen["greenhouse:acme:7003"]   # London
    assert (workspace / "reports" / "2026-11-17.md").exists()


def test_second_run_adds_nothing_new(workspace, fake_http, sheets, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    main.main(["run"])
    fake_http.calls.clear()
    monkeypatch.setenv("JOBSCAN_TODAY", "2026-11-18")
    main.main(["run"])
    assert not [c for c in fake_http.calls if "api.anthropic.com" in c["url"]]
    assert len(jobs_rows(sheets)) == 7
    assert len(sheets.tabs["Scan log"]) == 3                         # header + two runs


def test_jobs_already_on_the_dashboard_are_not_duplicated(workspace, fake_http, sheets, monkeypatch):
    """If data/seen.json is ever lost, the Jobs tab's keys still prevent duplicates."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    sheets.tabs["Jobs"].append(["greenhouse:acme:7001", "2026-11-01", "Acme Corp", "Old row"] + [""] * 15)
    main.main(["run"])
    keys = [r["Key"] for r in jobs_rows(sheets)]
    assert keys.count("greenhouse:acme:7001") == 1 and len(keys) == 7


def test_network_tab_is_filled_only_once(workspace, sheets):
    from jobscan import sheet_out
    csv_path = workspace / "network.csv"
    csv_path.write_text("h1,h2\nAcme Corp,Jane Doe\n")
    info = json.loads(os.environ["GOOGLE_SERVICE_ACCOUNT_JSON"])
    assert sheet_out.sync_network("test-sheet", info, str(csv_path)) == 1
    assert sheet_out.sync_network("test-sheet", info, str(csv_path)) == 0   # your edits are kept
    assert len(sheets.tabs["Network"]) == 2


def test_low_scores_and_ruled_out_jobs_stay_off_the_dashboard(workspace, fake_http, sheets, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")

    def reply(method, url, params, body):
        content = body["messages"][0]["content"]
        fit, travel = (8, 60) if "Field Operations" in content else ((3, None) if "Digital Delivery" in content else (7, None))
        text = json.dumps({"fit": fit, "why": "x", "gaps": "", "angle": "", "work_mode": "remote",
                           "location_ok": True, "pay_min": None, "pay_max": None,
                           "travel_pct": travel, "clearance_at_hire": False})
        return {"content": [{"type": "text", "text": text}], "usage": {"input_tokens": 1, "output_tokens": 1}}

    fake_http.routes.insert(0, ("api.anthropic.com", reply))
    main.main(["run"])
    rows = {r["Title"]: r for r in jobs_rows(sheets)}
    assert "Project Manager - Digital Delivery" not in rows          # fit 3: not shown
    assert "Program Manager, Field Operations" not in rows           # 60% travel: ruled out, not shown
    assert len(rows) == 5
    report = (workspace / "reports" / "2026-11-17.md").read_text()
    assert "Travel about 60%" in report                              # still recorded in the run report


def test_sheet_write_failure_keeps_jobs_for_next_run(workspace, fake_http, sheets, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    sheets.fail_appends = True
    with pytest.raises(Exception):
        main.main(["run"])
    assert not (workspace / "data" / "seen.json").exists()          # nothing marked as seen


def test_run_needs_the_service_account(workspace, monkeypatch):
    monkeypatch.delenv("GOOGLE_SERVICE_ACCOUNT_JSON")
    with pytest.raises(SystemExit, match="GOOGLE_SERVICE_ACCOUNT_JSON"):
        main.main(["run"])


def test_claude_errors_are_retried_next_day(workspace, fake_http, sheets, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    fake_http.routes.insert(0, ("api.anthropic.com", 401))
    main.main(["run"])
    seen = json.load(open(workspace / "data" / "seen.json"))["jobs"]
    assert "greenhouse:acme:7001" not in seen                        # not marked, so it's tried again
    log_row = dict(zip(sheets.tabs["Scan log"][0], sheets.tabs["Scan log"][1]))
    assert "couldn't be scored" in log_row["Notes"]


def test_scoring_cap_carries_over(workspace, fake_http, sheets, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    cfg = main.load_config()
    cfg["max_scored_first_run"] = 3
    main.run("run", cfg=cfg)
    calls = [c for c in fake_http.calls if "api.anthropic.com" in c["url"]]
    assert len(calls) == 3
    log_row = dict(zip(sheets.tabs["Scan log"][0], sheets.tabs["Scan log"][1]))
    assert "4 over the scoring cap" in log_row["Notes"]


def test_dry_run_saves_nothing(workspace, fake_http, sheets, capsys):
    assert main.main(["dry-run"]) == 0
    out = capsys.readouterr().out
    assert "Offline estimate" in out and "Nothing was saved" in out
    assert not (workspace / "data" / "seen.json").exists()
    assert not [c for c in fake_http.calls if "api.anthropic.com" in c["url"]]
    assert len(sheets.tabs["Jobs"]) == 1 and not sheets.appends


def test_seed_marks_everything_without_scoring(workspace, fake_http, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    main.main(["seed"])
    assert not [c for c in fake_http.calls if "api.anthropic.com" in c["url"]]
    seen = json.load(open(workspace / "data" / "seen.json"))["jobs"]
    assert len(seen) >= 8
    fake_http.calls.clear()
    main.main(["run"])
    assert not [c for c in fake_http.calls if "api.anthropic.com" in c["url"]]


def test_single_company_option(workspace, fake_http):
    main.main(["dry-run", "--company", "Gamma"])
    hosts = {c["url"].split("/")[2] for c in fake_http.calls} - {"oauth2.googleapis.com", "www.googleapis.com"}
    assert hosts == {"api.ashbyhq.com"}


def test_feeds_command(workspace, fake_http, capsys):
    code = main.main(["feeds"])
    out = capsys.readouterr().out
    assert "ERR  Broken Co" in out and "OK   Acme Corp" in out
    assert "6 of 7 feeds responded" in out and code == 1


def test_discovery_finds_feed_from_careers_page(workspace, fake_http, monkeypatch):
    page = '<a href="https://job-boards.greenhouse.io/acme">Open roles</a>'
    fake_http.routes.insert(0, ("delta.avature.net", "<html>avature.net careers</html>"))
    fake_http.routes.insert(0, ("www.stuut.example", page))
    # Stuut has no URL in the fixture sheet, so give it one.
    csv_path = workspace / "companies.csv"
    from conftest import FIX
    text = open(os.path.join(FIX, "companies.csv")).read().replace("Stuut,,To find", "Stuut,https://www.stuut.example/careers,To find")
    csv_path.write_text(text)
    monkeypatch.setenv("SHEET_COMPANIES_CSV", str(csv_path))

    assert main.main(["discover"]) == 0
    cache = json.load(open(workspace / "data" / "discovered.json"))["companies"]
    assert cache["Stuut"]["system"] == "Greenhouse" and cache["Stuut"]["confidence"] == "high"
    assert cache["Delta Air Lines"]["system"] == "Avature" and not cache["Delta Air Lines"]["url"]
    md = (workspace / "reports" / "discovery-2026-11-17.md").read_text()
    assert "Used automatically" in md and "Stuut" in md
    assert "Stuut,https://job-boards.greenhouse.io/acme,Greenhouse" in (workspace / "reports" / "discovery-latest.csv").read_text()

    # The daily scan now reads Stuut's discovered feed (it shares Acme's board, so it's de-duplicated).
    companies = sheet.load_companies("x")
    plans, not_scanned, _ = main.plan_feeds(companies, discover.feeds_from_cache(cache))
    assert "Stuut" not in [n for n, _ in not_scanned]


def test_discovery_name_guess_confidence(fake_http):
    from jobscan.models import Company
    fake_http.routes.insert(0, ("boards-api.greenhouse.io/v1/boards/acmecorp/jobs", {"jobs": []}))
    fake_http.routes.insert(0, ("boards-api.greenhouse.io/v1/boards/acmecorp", {"name": "Acme Corp"}))
    e = discover.discover_one(Company("Acme Corp", "", "To find"))
    assert e["system"] == "Greenhouse" and e["confidence"] == "high"
    fake_http.routes.insert(0, ("api.lever.co/v0/postings/zenith", [{"id": "1"}]))
    e = discover.discover_one(Company("Zenith", "", "To find"))
    assert e["system"] == "Lever" and e["confidence"] == "low"


def test_service_account_sheet_read(monkeypatch, fake_http):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption()).decode()
    info = {"client_email": "scanner@proj.iam.gserviceaccount.com", "private_key": pem, "private_key_id": "k1"}
    monkeypatch.setenv("GOOGLE_SERVICE_ACCOUNT_JSON", json.dumps(info))
    monkeypatch.delenv("SHEET_COMPANIES_CSV", raising=False)
    sheet._token_cache.clear()
    fake_http.routes.insert(0, ("oauth2.googleapis.com/token", {"access_token": "tok", "expires_in": 3600}))
    fake_http.routes.insert(0, ("sheets.googleapis.com/v4/spreadsheets/SID/values/Companies", {"values": [
        ["Company", "Careers page URL", "Hiring system", "Include"],
        ["Acme Corp", "https://job-boards.greenhouse.io/acme", "Greenhouse", "Yes"],
        ["Short Row"],
    ]}))
    cs = sheet.load_companies("SID")
    assert [c.name for c in cs] == ["Acme Corp", "Short Row"]
    api_call = [c for c in fake_http.calls if "sheets.googleapis.com" in c["url"]][0]
    assert api_call["headers"]["Authorization"] == "Bearer tok"
    token_call = [c for c in fake_http.calls if "oauth2" in c["url"]][0]
    assert token_call["json"]["assertion"].count(".") == 2


def test_public_sheet_error_message(monkeypatch, fake_http):
    monkeypatch.delenv("SHEET_COMPANIES_CSV", raising=False)
    monkeypatch.delenv("GOOGLE_SERVICE_ACCOUNT_JSON", raising=False)
    fake_http.routes.insert(0, ("docs.google.com/spreadsheets", "<!DOCTYPE html><html>Sign in</html>"))
    with pytest.raises(RuntimeError, match="Anyone with the link"):
        sheet.load_companies("SID")
    url = fake_http.calls[-1]["url"]
    assert "export?format=csv&gid=0" in url


# ---------------------------------------------------------------- closed postings

def _posting(sheets, key):
    header, *rows = sheets.tabs["Jobs"]
    row = next(r for r in rows if r[0] == key)
    return row[header.index("Posting")] if len(row) > header.index("Posting") else ""


def _without_7001(method, url, params, body):
    from conftest import fixture
    data = fixture("greenhouse_jobs.json")
    data["jobs"] = [j for j in data["jobs"] if j["id"] != 7001]
    return data


def test_posting_closes_after_two_missed_scans_and_reopens(workspace, fake_http, sheets, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    main.main(["run"])
    assert _posting(sheets, "greenhouse:acme:7001") == ""
    fake_http.routes.insert(0, ("boards-api.greenhouse.io/v1/boards/acme/jobs?", _without_7001))
    route = ("boards-api.greenhouse.io/v1/boards/acme/jobs", _without_7001)
    fake_http.routes.insert(0, route)
    monkeypatch.setenv("JOBSCAN_TODAY", "2026-11-18")
    main.main(["run"])
    assert _posting(sheets, "greenhouse:acme:7001") == ""             # one miss: could be a blip
    monkeypatch.setenv("JOBSCAN_TODAY", "2026-11-19")
    main.main(["run"])
    assert _posting(sheets, "greenhouse:acme:7001") == "Closed 2026-11-19"
    log_row = dict(zip(sheets.tabs["Scan log"][0], sheets.tabs["Scan log"][-1]))
    assert "1 postings closed" in log_row["Notes"]
    fake_http.routes.remove(route)
    monkeypatch.setenv("JOBSCAN_TODAY", "2026-11-20")
    main.main(["run"])
    assert _posting(sheets, "greenhouse:acme:7001") == ""             # it came back


def test_failed_or_capped_feeds_never_close_postings(workspace, fake_http, sheets, monkeypatch):
    from jobscan.sources import workday
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    main.main(["run"])
    # Acme's feed now fails, and Visa's Workday board is at its size cap.
    fake_http.routes.insert(0, ("boards-api.greenhouse.io/v1/boards/acme/jobs", 500))
    monkeypatch.setattr(workday, "MAX_JOBS", 1)
    for day in ("2026-11-18", "2026-11-19", "2026-11-20"):
        monkeypatch.setenv("JOBSCAN_TODAY", day)
        main.main(["run"])
    assert _posting(sheets, "greenhouse:acme:7001") == ""
    assert _posting(sheets, "workday:visa/Visa:R123456") == ""


# ---------------------------------------------------------------- duplicate postings

def _with_twin(method, url, params, body):
    from conftest import fixture
    data = fixture("greenhouse_jobs.json")
    twin = dict(data["jobs"][0], id=7099, location={"name": "Remote - US"},
                absolute_url="https://job-boards.greenhouse.io/acme/jobs/7099")
    data["jobs"].append(twin)
    return data


def test_duplicate_postings_share_one_claude_call(workspace, fake_http, sheets, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    fake_http.routes.insert(0, ("boards-api.greenhouse.io/v1/boards/acme/jobs/7099",
                                {"id": 7099, "content": "&lt;p&gt;Same role, remote.&lt;/p&gt;"}))
    fake_http.routes.insert(1, ("boards-api.greenhouse.io/v1/boards/acme/jobs", _with_twin))
    main.main(["run"])
    calls = [c for c in fake_http.calls if "api.anthropic.com" in c["url"]]
    titles = [c["json"]["messages"][0]["content"].split("\n")[1] for c in calls]
    assert titles.count("Title: Senior Program Manager, Finance Systems") == 1
    rows = {r["Key"]: r for r in jobs_rows(sheets)}
    assert rows["greenhouse:acme:7099"]["Fit"] == rows["greenhouse:acme:7001"]["Fit"] == 9
    log_row = dict(zip(sheets.tabs["Scan log"][0], sheets.tabs["Scan log"][1]))
    assert "1 duplicate postings reused a score" in log_row["Notes"]


def test_a_later_duplicate_reuses_the_remembered_score(workspace, fake_http, sheets, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    main.main(["run"])
    fake_http.calls.clear()
    fake_http.routes.insert(0, ("boards-api.greenhouse.io/v1/boards/acme/jobs/7099",
                                {"id": 7099, "content": "&lt;p&gt;Same role, remote.&lt;/p&gt;"}))
    fake_http.routes.insert(1, ("boards-api.greenhouse.io/v1/boards/acme/jobs", _with_twin))
    monkeypatch.setenv("JOBSCAN_TODAY", "2026-11-18")
    main.main(["run"])
    assert not [c for c in fake_http.calls if "api.anthropic.com" in c["url"]]
    rows = {r["Key"]: r for r in jobs_rows(sheets)}
    assert rows["greenhouse:acme:7099"]["Fit"] == 9 and rows["greenhouse:acme:7099"]["Found"] == "2026-11-18"


# ---------------------------------------------------------------- resume from Drive

def _docx(paragraphs):
    import io
    import zipfile
    body = "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paragraphs)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml", f'<w:document xmlns:w="x"><w:body>{body}</w:body></w:document>')
    return buf.getvalue()


def test_resume_is_read_from_the_drive_baseline_folder(workspace, fake_http, sheets, monkeypatch):
    from conftest import FakeResponse
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    paras = ["MICHAEL PERUMAL", "Somewhere, NY 11111 | 555-123-4567 | ME@EXAMPLE.COM | linkedin.com/in/me",
             "UPDATED HEADLINE FROM DRIVE", "Led the Coupa &amp; NetSuite program. " * 20]
    docx_bytes = _docx(paras)
    fake_http.routes.insert(0, ("www.googleapis.com/drive/v3/files/doc1", lambda m, u, p, b: FakeResponse(200, docx_bytes, u)))
    fake_http.routes.insert(0, ("www.googleapis.com/drive/v3/files?", None))
    fake_http.routes[0] = ("www.googleapis.com/drive/v3/files", lambda m, u, p, b: (
        FakeResponse(200, docx_bytes, u) if (p or {}).get("alt") == "media" else
        {"files": [{"id": "pdf1", "name": "Michael Perumal.pdf", "mimeType": "application/pdf"},
                   {"id": "doc1", "name": "Michael Perumal.docx",
                    "mimeType": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}]}))
    main.main(["run"])
    system = next(c for c in fake_http.calls if "api.anthropic.com" in c["url"])["json"]["system"][0]["text"]
    assert "UPDATED HEADLINE FROM DRIVE" in system and "Coupa & NetSuite" in system
    assert "555-123-4567" not in system and "ME@EXAMPLE.COM" not in system and "11111" not in system
    listing = next(c for c in fake_http.calls if "drive/v3/files" in c["url"] and (c["params"] or {}).get("q"))
    assert "1PEy4yX_DAsREZ2bpD0LcLvxPl8zuuzUd" in listing["params"]["q"]


def test_resume_falls_back_to_the_repo_copy(workspace, fake_http, sheets, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    fake_http.routes.insert(0, ("www.googleapis.com/drive/v3/files", 403))
    main.main(["run"])
    system = next(c for c in fake_http.calls if "api.anthropic.com" in c["url"])["json"]["system"][0]["text"]
    assert "Dynamics 365" in system                                   # profile/resume.md
    log_row = dict(zip(sheets.tabs["Scan log"][0], sheets.tabs["Scan log"][1]))
    assert "Couldn't read the resume from Drive (HTTP 403)" in log_row["Notes"]


def test_a_job_you_logged_yourself_is_matched_not_duplicated(workspace, fake_http, sheets, monkeypatch):
    """Mike logs an application from the dashboard with the posting's link before the scanner finds it.
    The scan then fills in that row (real key, fit, location) instead of adding a second one."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    header = sheets.tabs["Jobs"][0]
    row = [""] * len(header)
    for k, v in {"Key": "manual:1795000000000", "Found": "2026-11-15", "Company": "Acme",
                 "Title": "Sr PM Finance Systems", "Status": "Applied", "Status date": "2026-11-15",
                 "Link": "https://boards.greenhouse.io/acme/jobs/7001?gh_src=linkedin"}.items():
        row[header.index(k)] = v
    sheets.tabs["Jobs"].append(row)
    assert main.main(["run"]) == 0
    rows = jobs_rows(sheets)
    assert len(rows) == 7                                            # 7 scored, one of them was the logged job
    mine = rows[0]
    assert mine["Key"] == "greenhouse:acme:7001" and mine["Status"] == "Applied"
    assert mine["Title"] == "Sr PM Finance Systems"                  # his wording is kept
    assert mine["Fit"] == 9 and mine["Location"].startswith("New York")
    assert mine["Link"].endswith("gh_src=linkedin")                  # and his link
    assert [r["Key"] for r in rows].count("greenhouse:acme:7001") == 1
    log_row = dict(zip(sheets.tabs["Scan log"][0], sheets.tabs["Scan log"][1]))
    assert "1 job you logged yourself matched" in log_row["Notes"]


def test_a_capped_search_never_closes_postings():
    """Readers that run several searches report when one stopped at its cap (Amazon, Apple, Google)."""
    from types import SimpleNamespace
    from jobscan.digest import RunStats
    from jobscan.models import Company, Job, JobList

    def feed(truncated):
        jobs = JobList([Job(company="A", source="amazon", board="us", job_id="1", title="PM")], truncated=truncated)
        return SimpleNamespace(system="Amazon Jobs", board_key="us", module=SimpleNamespace(),
                               list_jobs=lambda company: jobs)
    for truncated, expect in ((True, set()), (False, {"amazon:us:"})):
        stats = RunStats(date="2026-11-18", mode="run", companies_total=1)
        _, complete = main.collect([(Company("Amazon", "", ""), feed(truncated))], {"fetch_workers": 1}, stats)
        assert complete == expect
