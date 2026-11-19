from conftest import fixture  # noqa: F401

from jobscan.sources import feed_for, fetch_details
from jobscan.sources import oracle, workday


def test_feed_for_detects_each_system():
    cases = {
        "https://job-boards.greenhouse.io/stripe": ("Greenhouse", "stripe"),
        "https://boards.greenhouse.io/embed/job_board?for=acme": ("Greenhouse", "acme"),
        "https://jobs.lever.co/palantir": ("Lever", "palantir"),
        "https://jobs.ashbyhq.com/mistral.ai": ("Ashby", "mistral.ai"),
        "https://jobs.smartrecruiters.com/AECOM2": ("SmartRecruiters", "AECOM2"),
        "https://visa.wd5.myworkdayjobs.com/Visa": ("Workday", "visa/Visa"),
        "https://adobe.wd5.myworkdayjobs.com/en-US/external_experienced/details/x": ("Workday", "adobe/external_experienced"),
        "https://wd1.myworkdaysite.com/recruiting/acme/External": ("Workday", "acme/External"),
        "https://jpmc.fa.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1001":
            ("Oracle Recruiting Cloud", "jpmc.fa.oraclecloud.com/CX_1001"),
    }
    for url, (system, key) in cases.items():
        f = feed_for(url)
        assert f is not None, url
        assert (f.system, f.board_key) == (system, key), url


def test_oracle_vanity_domain_needs_system_column():
    url = "https://careers.oracle.com/en/sites/jobsearch"
    assert feed_for(url) is None or feed_for(url).system == "Oracle Recruiting Cloud"
    f = feed_for(url, "Oracle Recruiting Cloud")
    assert f.system == "Oracle Recruiting Cloud" and f.board["site"] == "jobsearch"


def test_unsupported_urls_return_none():
    for url in ("https://acme.icims.com/jobs", "https://careers.example.com/us/en", "",
                "https://www.metacareers.com/jobs"):
        assert feed_for(url) is None, url


def test_blocked_in_system_column_skips_the_site():
    assert feed_for("https://delta.avature.net/en_US/careers", "Avature").system == "Avature"
    assert feed_for("https://delta.avature.net/en_US/careers", "Avature (blocked)") is None


def test_greenhouse_list_and_details(fake_http):
    f = feed_for("https://job-boards.greenhouse.io/acme")
    jobs = f.list_jobs("Acme Corp")
    assert len(jobs) == 4
    j = next(x for x in jobs if x.job_id == "7001")
    assert j.location.startswith("New York, NY") and j.url.endswith("/7001")
    fetch_details(j)
    assert "NetSuite" in j.description and "<" not in j.description
    assert (j.pay_min, j.pay_max) == (190000, 230000)
    detail_call = [c for c in fake_http.calls if c["url"].endswith("/jobs/7001")][0]
    assert detail_call["params"] == {"pay_transparency": "true"}


def test_lever(fake_http):
    jobs = feed_for("https://jobs.lever.co/beta").list_jobs("Beta Inc")
    j = jobs[0]
    assert j.title == "Implementation Manager" and j.remote is True and j.extra["country"] == "US"
    assert (j.pay_min, j.pay_max) == (185000, 215000)
    assert "Lead NetSuite rollouts" in j.description and "<li>" not in j.description


def test_ashby_skips_unlisted_and_reads_comp(fake_http):
    jobs = feed_for("https://jobs.ashbyhq.com/gamma").list_jobs("Gamma")
    assert [j.job_id for j in jobs] == ["ab-1", "ab-2"]
    j = jobs[0]
    assert "Remote (US)" in j.location and j.workplace == "hybrid"
    assert (j.pay_min, j.pay_max) == (170000, 200000)
    assert jobs[1].extra["country"] == "Germany"


def test_smartrecruiters_reads_board_and_details(fake_http):
    f = feed_for("https://jobs.smartrecruiters.com/AECOM2")
    jobs = f.list_jobs("AECOM")
    assert len(jobs) == 2
    searches = [c for c in fake_http.calls if c["url"].endswith("/postings")]
    assert len(searches) == 1 and "q" not in searches[0]["params"]
    j = next(x for x in jobs if x.job_id == "744000001")
    fetch_details(j)
    assert "billing system" in j.description and "PMP" in j.description


def test_workday_reads_board_and_details(fake_http):
    f = feed_for("https://visa.wd5.myworkdayjobs.com/Visa")
    jobs = f.list_jobs("Visa")
    assert len(jobs) == 2
    post = [c for c in fake_http.calls if c["method"] == "POST"][0]
    assert post["json"]["searchText"] == "" and post["json"]["limit"] == workday.PAGE
    j = next(x for x in jobs if x.job_id == "R123456")
    assert j.location == "2 Locations"
    fetch_details(j)
    assert "Remote - USA" in j.location and j.workplace == "hybrid"
    assert "Dynamics 365" in j.description and j.extra["country"] == "United States of America"


def test_workday_total_only_on_first_page(fake_http):
    """Live Workday sites return total=0 after the first page; paging must keep going."""
    pages = {0: {"total": 45, "jobPostings": [{"title": f"Job {i}", "externalPath": f"/job/x/Job_{i}"} for i in range(20)]},
             20: {"total": 0, "jobPostings": [{"title": f"Job {i}", "externalPath": f"/job/x/Job_{i}"} for i in range(20, 40)]},
             40: {"total": 0, "jobPostings": [{"title": f"Job {i}", "externalPath": f"/job/x/Job_{i}"} for i in range(40, 45)]}}
    fake_http.routes.insert(0, ("acme.wd1.myworkdayjobs.com/wday/cxs/acme/Ext/jobs",
                                lambda m, u, p, body: pages[body["offset"]]))
    jobs = feed_for("https://acme.wd1.myworkdayjobs.com/Ext").list_jobs("Acme")
    assert len(jobs) == 45


def test_oracle_reads_board_and_details(fake_http):
    f = feed_for("https://jpmc.fa.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1001")
    jobs = f.list_jobs("JPMorgan Chase")
    assert len(jobs) == 1
    j = jobs[0]
    assert "New York, NY" in j.location and j.workplace == "hybrid"
    call = [c for c in fake_http.calls if "recruitingCEJobRequisitions" in c["url"]][0]
    finder = call["params"]["finder"]
    assert "siteNumber=CX_1001" in finder and "limit=200" in finder and "keyword" not in finder
    assert call["params"]["expand"] == "requisitionList.secondaryLocations"   # without it, no job list
    fetch_details(j)
    assert "SOX" in j.description and "ERP implementation" in j.description


def test_oracle_vanity_sites(fake_http):
    oracle._site_cache.clear()
    # careers.oracle.com: real site number in a data attribute, API on a separate cloud host.
    fake_http.routes.insert(0, ("careers.example.com/en/sites/jobsearch",
                                '<html data-sitenumber="CX_45001"><link href="https://eeho.fa.us2.oraclecloud.com/x.css">'))
    b = oracle.parse_board("https://careers.example.com/en/sites/jobsearch")
    assert oracle.resolve(b) == ("eeho.fa.us2.oraclecloud.com", "CX_45001")
    # careers.ti.com: no attribute; the path segment ("CX") is the site number.
    fake_http.routes.insert(0, ("careers.ti.example/en/sites/CX",
                                '<script src="https://edbz.fa.us2.oraclecloud.com/a.js"></script>'))
    b = oracle.parse_board("https://careers.ti.example/en/sites/CX")
    assert oracle.resolve(b) == ("edbz.fa.us2.oraclecloud.com", "CX")
    # Dell: attribute present, API served on the vanity host itself.
    fake_http.routes.insert(0, ("dell.example/hcmUI/CandidateExperience/en/sites/careers",
                                '<html data-sitenumber="CX_1001">'))
    b = oracle.parse_board("https://dell.example/hcmUI/CandidateExperience/en/sites/careers")
    assert oracle.resolve(b) == ("dell.example", "CX_1001")
