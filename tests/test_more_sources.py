"""Offline tests for the readers added for company career sites and the newer hiring systems.
Each fixture is a trimmed copy of what the live site returned when the reader was written."""
from __future__ import annotations

import json

import pytest

from jobscan.sources import eightfold, feed_for, fetch_details
from jobscan.sources.shopify import decode_turbo_stream


def route(fake_http, needle, body):
    fake_http.routes.insert(0, (needle, body))


def paged(key, pages):
    """A route that answers with pages[n] where n comes from the request's `key` parameter."""
    def respond(method, url, params, body):
        n = (params or {}).get(key) if params else (body or {}).get(key)
        return pages.get(n, pages.get("default"))
    return respond


# ---------------------------------------------------------------- detection

@pytest.mark.parametrize("url,system,expected", [
    ("https://explore.jobs.netflix.net/careers?domain=netflix.com", "Eightfold", "Eightfold"),
    ("https://lockheedmartin.eightfold.ai/careers", "", "Eightfold"),
    ("https://www.disneycareers.com/en/search-jobs", "Radancy", "Radancy"),
    ("https://jobs.intuit.com/search-jobs", "Radancy", "Radancy"),
    ("https://careers.amd.com/careers-home/jobs", "Jibe", "Jibe"),
    ("https://apply.deloitte.com/en_US/careers/SearchJobs", "Avature", "Avature"),
    ("https://careers.altria.com/search/", "SuccessFactors", "SuccessFactors"),
    ("https://ats.rippling.com/reserv/jobs", "", "Rippling"),
    ("https://www.comeet.com/jobs/cyera/17.008", "", "Comeet"),
    ("https://jobs.deel.com/job-boards/klarna", "Deel", "Deel"),
    ("https://www.amazon.jobs/en/", "", "Amazon Jobs"),
    ("https://jobs.apple.com/en-us/search?location=new-york-city-NYC", "", "Apple Jobs"),
    ("https://www.google.com/about/careers/applications/jobs/results", "", "Google Careers"),
    ("https://www.ibm.com/careers/search", "", "IBM Careers"),
    ("https://www.atlassian.com/company/careers/all-jobs", "", "Atlassian Careers"),
    ("https://www.shopify.com/careers", "", "Shopify Careers"),
    ("https://www.tesla.com/careers/search/?country=US", "", "Tesla Careers"),
    ("https://jobs.uber.com/en/jobs/", "", "Uber Careers"),
    ("https://careers.cognizant.com/us-en/jobs/", "", "Cognizant Careers"),
    ("https://jobs.ashbyhq.com/monday.com", "", "Ashby"),
    ("https://rb.wd5.myworkdayjobs.com/FRS?hiringCompany=abc123", "", "Workday"),
])
def test_detects_new_systems(url, system, expected):
    f = feed_for(url, system)
    assert f is not None and f.system == expected, url


def test_vanity_domains_need_the_system_column():
    assert feed_for("https://careers.amd.com/careers-home/jobs") is None
    assert feed_for("https://careers.altria.com/search/") is None
    assert feed_for("https://www.brunswick.com/careers/search-jobs", "Custom") is None
    # Eightfold on a company domain also needs ?domain= in the URL
    assert feed_for("https://careers.appliedmaterials.com/careers", "Eightfold") is None
    assert feed_for("https://careers.micron.com/careers?domain=micron.com", "Eightfold").system == "Eightfold"


def test_workday_url_filters_become_facets(fake_http):
    f = feed_for("https://rb.wd5.myworkdayjobs.com/FRS?hiringCompany=abc123")
    assert f.board_key == "rb/FRS?hiringCompany=abc123"
    route(fake_http, "rb.wd5.myworkdayjobs.com/wday/cxs/rb/FRS/jobs",
          {"total": 1, "jobPostings": [{"title": "Product Owner", "externalPath": "/job/New-York-NY/Product-Owner_R1",
                                        "locationsText": "New York, NY"}]})
    jobs = f.list_jobs("Federal Reserve Bank of New York")
    assert jobs[0].key == "workday:rb/FRS?hiringCompany=abc123:R1"
    assert fake_http.calls[-1]["json"]["appliedFacets"] == {"hiringCompany": ["abc123"]}
    plain = feed_for("https://visa.wd5.myworkdayjobs.com/Visa?utm_source=x")
    assert plain.board_key == "visa/Visa"


# ---------------------------------------------------------------- Eightfold

PCSX_PAGE = {"data": {"count": 2, "positions": [
    {"id": 101, "name": "Program Manager, Finance Systems", "locations": ["New York, NY, United States"],
     "postedTs": 1795000000, "workLocationOption": "hybrid", "positionUrl": "/careers/job/101"},
    {"id": 102, "name": "Technical Program Manager", "standardizedLocations": ["Remote, United States"],
     "postedTs": 1794900000, "workLocationOption": "remote_local", "positionUrl": "/careers/job/102"},
]}}


def test_eightfold_pcsx_reads_domain_from_page_and_details(fake_http):
    eightfold._api_cache.clear()
    route(fake_http, "lockheedmartin.eightfold.ai/careers", '<script>var x = {"domain":"lockheedmartin.com"}</script>')
    route(fake_http, "/api/pcsx/search", PCSX_PAGE)
    route(fake_http, "/api/pcsx/position_details", {"data": {"jobDescription": "<p>Run the <b>PMO</b>.</p>",
                                                             "workLocationOption": "hybrid"}})
    f = feed_for("https://lockheedmartin.eightfold.ai/careers", "Eightfold")
    jobs = f.list_jobs("Lockheed Martin")
    assert [j.job_id for j in jobs] == ["101", "102"]
    assert jobs[0].url == "https://lockheedmartin.eightfold.ai/careers/job/101"
    assert jobs[1].remote is True and jobs[1].location == "Remote, United States"
    search = [c for c in fake_http.calls if "/api/pcsx/search" in c["url"]][-1]
    assert search["params"]["domain"] == "lockheedmartin.com" and search["params"]["location"] == "United States"
    fetch_details(jobs[0])
    assert "PMO" in jobs[0].description


def test_eightfold_falls_back_to_v2(fake_http):
    eightfold._api_cache.clear()
    route(fake_http, "explore.jobs.netflix.net/careers", "<html></html>")
    route(fake_http, "/api/pcsx/search", 404)
    route(fake_http, "/api/apply/v2/jobs", {"count": 1, "positions": [
        {"id": 55, "name": "Program Manager, Studio", "locations": ["New York, New York"], "t_create": 1795000000,
         "canonicalPositionUrl": "https://explore.jobs.netflix.net/careers/job/55"}]})
    route(fake_http, "/api/apply/v2/jobs/55", {"job_description": "<p>Lead programs</p>"})
    f = feed_for("https://explore.jobs.netflix.net/careers?domain=netflix.com", "Eightfold")
    jobs = f.list_jobs("Netflix")
    assert len(jobs) == 1 and jobs[0].extra["api"] == "v2" and jobs[0].location == "New York, New York"
    fetch_details(jobs[0])
    assert "Lead programs" in jobs[0].description


# ---------------------------------------------------------------- Radancy

RADANCY_HTML = """
<section id="search-results" data-total-pages="1" data-total-results="2">
<ul>
 <li><a href="/en/job/new-york/senior-program-manager/391/123" data-job-id="123">
   <h2>Senior Program Manager</h2><span class="job-location">New York, New York</span>
   <span class="job-date-posted">11/14/2026</span></a></li>
 <li><a href="/en/job/remote/project-manager/391/124" data-job-id="124">
   <h2>Project Manager</h2><span class="job-location">Remote, United States</span></a></li>
</ul></section>"""


def test_radancy_lists_and_reads_description(fake_http):
    route(fake_http, "disneycareers.com/en/search-jobs/results", {"results": RADANCY_HTML})
    route(fake_http, "disneycareers.com/en/job/new-york",
          '<div class="ats-description"><p>Own the release plan.</p><ul><li>Agile</li></ul></div>')
    f = feed_for("https://www.disneycareers.com/en/search-jobs", "Radancy")
    assert f.board_key == "www.disneycareers.com/en"
    jobs = f.list_jobs("Walt Disney Company")
    assert [j.title for j in jobs] == ["Senior Program Manager", "Project Manager"]
    assert jobs[0].url == "https://www.disneycareers.com/en/job/new-york/senior-program-manager/391/123"
    assert jobs[1].remote is True
    call = [c for c in fake_http.calls if "search-jobs/results" in c["url"]][0]
    assert call["headers"]["X-Requested-With"] == "XMLHttpRequest" and call["params"]["RecordsPerPage"] == 100
    fetch_details(jobs[0])
    assert "Own the release plan." in jobs[0].description and "- Agile" in jobs[0].description


# ---------------------------------------------------------------- Jibe

def test_jibe_reads_pages_with_descriptions(fake_http):
    page1 = {"totalCount": 101, "jobs": [{"data": {"title": f"Role {i}", "slug": str(i), "req_id": str(i),
                                                   "description": "<p>x</p>", "full_location": "Austin, TX",
                                                   "country_code": "US"}} for i in range(100)]}
    page2 = {"totalCount": 101, "jobs": [{"data": {"title": "Program Manager", "slug": "R900", "req_id": "R900",
                                                   "description": "<p>Drive <b>programs</b></p>",
                                                   "full_location": "New York, NY", "location_type": "Hybrid",
                                                   "country_code": "US", "posted_date": "2026-11-15"}}]}
    route(fake_http, "careers.amd.com/api/jobs", paged("page", {1: page1, 2: page2}))
    f = feed_for("https://careers.amd.com/careers-home/jobs", "Jibe")
    jobs = f.list_jobs("AMD")
    assert len(jobs) == 101
    pm = next(j for j in jobs if j.job_id == "R900")
    assert pm.url == "https://careers.amd.com/careers-home/jobs/R900" and pm.workplace == "hybrid"
    assert "Drive programs" in pm.description


# ---------------------------------------------------------------- Avature

AVATURE_LIST = """<html><body><div>2 jobs</div>
<article class="article--result"><h3><a href="https://apply.deloitte.com/en_US/careers/JobDetail/Program-Senior-Manager/360540">
 Program Senior Manager</a></h3>
 <div class="article__header__text__subtitle"><span>Deloitte US</span> | <span>Deloitte &amp; Touche LLP</span> |
 <span>New York, New York, United States</span></div>
 <a href="https://apply.deloitte.com/en_US/careers/JobDetail/Program-Senior-Manager/360540" class="share">Share</a>
</article></body></html>"""
AVATURE_DETAIL = """<script type="application/ld+json">{"@context":"https://schema.org/","@type":"JobPosting",
 "title":"Program Senior Manager","description":"<p>Lead the PMO for a finance transformation.</p>",
 "datePosted":"2026-11-10","jobLocation":{"@type":"Place","address":{"addressLocality":"","addressCountry":null}}}
</script>"""


def test_avature_keyword_search_and_json_ld(fake_http):
    route(fake_http, "apply.deloitte.com/en_US/careers/SearchJobs", AVATURE_LIST)
    route(fake_http, "apply.deloitte.com/en_US/careers/JobDetail", AVATURE_DETAIL)
    f = feed_for("https://apply.deloitte.com/en_US/careers/SearchJobs", "Avature")
    jobs = f.list_jobs("Deloitte")
    assert len(jobs) == 1                                   # same posting found by every keyword
    j = jobs[0]
    assert j.job_id == "360540" and j.location == "New York, New York, United States"
    searches = [c["url"] for c in fake_http.calls if "SearchJobs" in c["url"]]
    assert any("search=program+manager" in u for u in searches) and any("search=PMO" in u for u in searches)
    fetch_details(j)
    assert "finance transformation" in j.description and j.posted == "2026-11-10"


def test_avature_lenovo_subtitle(fake_http):
    html = """<div>105 jobs</div><article class="article--result"><h3>
      <a href="https://jobs.lenovo.com/en_US/careers/JobDetail/Senior-Program-Manager/81569">Senior Program Manager</a></h3>
      <div class="article__header__text__subtitle"><span> United States of America, North Carolina, Morrisville </span><br>
      <span> Req #: WD00105129 </span><br><span> Posted 18-Sep-2026 </span></div></article>"""
    route(fake_http, "jobs.lenovo.com/en_US/careers/SearchJobs", html)
    jobs = feed_for("https://jobs.lenovo.com/en_US/careers/SearchJobs", "Avature").list_jobs("Lenovo", ["program manager"])
    assert jobs[0].location == "United States of America, North Carolina, Morrisville"
    assert jobs[0].posted == "18-Sep-2026"


def test_waf_challenge_is_reported_as_an_error(fake_http):
    from conftest import FakeResponse
    from jobscan.http import HttpError

    class Challenge(FakeResponse):
        headers = {"x-amzn-waf-action": "challenge"}

    route(fake_http, "delta.avature.net", Challenge(202, "", "https://delta.avature.net"))
    f = feed_for("https://delta.avature.net/en_US/careers/SearchJobs", "Avature")
    with pytest.raises(HttpError) as err:
        f.list_jobs("Delta Air Lines")
    assert err.value.status == 202


# ---------------------------------------------------------------- SuccessFactors

def test_successfactors(fake_http):
    def respond(method, url, params, body):
        if body["pageNumber"] == 0:
            return {"totalJobs": 2, "jobSearchResult": [
                {"response": {"id": "9001", "unifiedStandardTitle": "Program Manager", "unifiedUrlTitle": "Program-Manager",
                              "jobLocationShort": ["Richmond, VA, US"], "cust_workModel": ["Hybrid"],
                              "jobLocationCountry": ["United States"], "unifiedStandardStart": "2026-11-01"}},
                {"response": {"id": "9002", "unifiedStandardTitle": "PMO Lead", "unifiedUrlTitle": "PMO-Lead",
                              "jobLocationShort": ["Remote, US"], "cust_workModel": ["Remote"]}}]}
        return {"totalJobs": 2, "jobSearchResult": []}
    route(fake_http, "careers.altria.com/services/recruiting/v1/jobs", respond)
    route(fake_http, "careers.altria.com/job/PMO-Lead", '<div itemprop="description"><p>Run the PMO.</p></div>')
    f = feed_for("https://careers.altria.com/search/", "SuccessFactors")
    jobs = f.list_jobs("Altria")
    assert [j.job_id for j in jobs] == ["9001", "9002"]
    assert jobs[1].url == "https://careers.altria.com/job/PMO-Lead/9002-en_US" and jobs[1].remote is True
    fetch_details(jobs[1])
    assert jobs[1].description == "Run the PMO."


# ---------------------------------------------------------------- Rippling and Comeet

def test_rippling(fake_http):
    route(fake_http, "api.rippling.com/platform/api/ats/v1/board/reserv/jobs",
          [{"uuid": "u-1", "name": "Program Manager", "url": "https://ats.rippling.com/reserv/jobs/u-1",
            "workLocation": {"label": "Hybrid (New York, NY)"}}])
    route(fake_http, "api.rippling.com/platform/api/ats/v1/board/reserv/jobs/u-1",
          {"description": {"company": "<p>About Reserv</p>", "role": "<p>Lead claims programs</p>"},
           "workLocations": [{"label": "New York, NY"}], "createdOn": "2026-11-12"})
    jobs = feed_for("https://ats.rippling.com/reserv/jobs").list_jobs("Reserv")
    assert jobs[0].title == "Program Manager" and jobs[0].board == "reserv"
    fetch_details(jobs[0])
    assert "Lead claims programs" in jobs[0].description and jobs[0].location == "New York, NY"


def test_comeet(fake_http):
    data = [{"name": "Senior Program Manager", "uid": "AB.123", "workplace_type": "Hybrid",
             "location": {"name": "New York", "country": "US", "city": "New York", "is_remote": False},
             "url_comeet_hosted_page": "https://www.comeet.com/jobs/cyera/17.008/senior-program-manager/AB.123",
             "custom_fields": {"details": [{"name": "Description", "value": "<p>Own delivery.</p>"}]}}]
    route(fake_http, "comeet.com/jobs/cyera/17.008",
          f"<script>window.COMPANY_POSITIONS_DATA = {json.dumps(data)};\nvar other = 1;</script>")
    jobs = feed_for("https://www.comeet.com/jobs/cyera/17.008").list_jobs("Cyera")
    assert jobs[0].job_id == "AB.123" and jobs[0].extra["country"] == "US"
    assert "Own delivery." in jobs[0].description


# ---------------------------------------------------------------- company sites

def _amz_loc(kind, state, city, norm=None):
    return json.dumps({"type": kind, "normalizedStateName": state, "city": city,
                       "normalizedLocation": norm or f"{city}, {state}, USA", "location": f"US, {city}"})


def test_amazon_reads_new_york_and_us_remote(fake_http):
    nyc = {"hits": 1, "jobs": [{
        "id_icims": "3100", "title": "Sr. Program Manager", "normalized_location": "New York, New York, USA",
        "job_path": "/en/jobs/3100/sr-program-manager", "posted_date": "November 14, 2026",
        "description": "Lead programs.", "basic_qualifications": "- 5+ years", "preferred_qualifications": "- PMP",
        "country_code": "USA", "locations": [_amz_loc("ONSITE", "New York", "New York")]}]}
    us = {"hits": 4, "jobs": [
        {"id_icims": "3100", "title": "Sr. Program Manager", "normalized_location": "New York, New York, USA",
         "job_path": "/en/jobs/3100/sr-program-manager", "country_code": "USA"},
        {"id_icims": "3200", "title": "Program Manager, AWS Finance", "normalized_location": "Virginia, USA",
         "location": "US, VA, Virtual Location - Virginia", "job_path": "/en/jobs/3200/pm", "country_code": "USA",
         "locations": [_amz_loc("VIRTUAL", "Virginia", "Virtual Location - Virginia", "Virginia, USA")]},
        {"id_icims": "3300", "title": "Program Manager, Ops", "normalized_location": "New Hampshire, USA",
         "job_path": "/en/jobs/3300/pm", "country_code": "USA",
         "locations": [_amz_loc("VIRTUAL", "New Hampshire", "Virtual Location - New Hampshi", "New Hampshire, USA"),
                       _amz_loc("VIRTUAL", "New York", "Virtual Location - New York", "New York, USA")]},
        {"id_icims": "3400", "title": "Program Manager, Devices", "normalized_location": "Seattle, Washington, USA",
         "job_path": "/en/jobs/3400/pm", "country_code": "USA",
         "locations": [_amz_loc("ONSITE", "Washington", "Seattle"), _amz_loc("ONSITE", "New York", "New York")]}]}

    def respond(method, url, params, body):
        return nyc if "normalized_city_name[]" in params else us
    route(fake_http, "amazon.jobs/en/search.json", respond)
    f = feed_for("https://www.amazon.jobs/en/")
    jobs = f.list_jobs("Amazon")
    by = {j.job_id: j for j in jobs}
    assert set(by) == {"3100", "3200", "3300", "3400"} and f.board_key == "us"
    assert by["3100"].url == "https://www.amazon.jobs/en/jobs/3100/sr-program-manager" and "PMP" in by["3100"].description
    assert by["3200"].remote is True and by["3200"].extra["remote_places"] == ["Virginia"]
    assert by["3200"].location == "Virtual (remote): Virginia"
    assert by["3300"].extra["remote_places"] == ["New Hampshire", "New York"]
    assert "New York, New York, USA" in by["3400"].location      # second location of a Seattle-based role
    calls = [c["params"] for c in fake_http.calls if "amazon.jobs" in c["url"]]
    assert calls[0]["normalized_city_name[]"] == "New York"
    assert {c.get("base_query") for c in calls[1:]} >= {"program manager", "project manager"}
    assert all(c["normalized_country_code[]"] == "USA" and c["sort"] == "recent" for c in calls[1:])
    assert jobs.truncated is False


def _apple_page(payload: dict) -> str:
    inner = json.dumps(json.dumps(payload))
    return f"<script>window.__staticRouterHydrationData = JSON.parse({inner});</script>"


def test_apple_reads_new_york_and_us_home_office(fake_http):
    def results(*rows):
        return {"loaderData": {"search": {"totalRecords": len(rows), "searchResults": list(rows)}}}
    nyc_role = {"id": "PIPE-200", "positionId": "200", "postingTitle": "Engineering Program Manager",
                "transformedPostingTitle": "engineering-program-manager", "postDateInGMT": "2026-11-13",
                "locations": [{"name": "New York City", "countryName": "United States of America"}],
                "jobSummary": "Drive launches.", "homeOffice": False}
    seattle_home = {"id": "PIPE-300", "positionId": "300", "postingTitle": "Program Manager, Retail Ops",
                    "transformedPostingTitle": "program-manager-retail-ops",
                    "locations": [{"name": "Seattle", "countryName": "United States of America"}],
                    "jobSummary": "Remote role.", "homeOffice": True}
    us_home = {"id": "PIPE-400", "positionId": "400", "postingTitle": "Program Manager, Education",
               "locations": [{"name": "United States", "countryName": "United States of America"}], "homeOffice": True}
    detail = {"loaderData": {"jobDetails": {"jobsData": {"description": "Own schedules.",
                                                         "minimumQualifications": "PMP preferred"}}}}
    route(fake_http, "jobs.apple.com/en-us/details/200", _apple_page(detail))
    route(fake_http, "jobs.apple.com/en-us/search?location=new-york-city-NYC", _apple_page(results(nyc_role)))
    route(fake_http, "jobs.apple.com/en-us/search?location=united-states-USA",
          lambda m, url, p, b: _apple_page(results(seattle_home, us_home) if "homeOffice=true" in url else results()))
    jobs = feed_for("https://jobs.apple.com/en-us/search?location=new-york-city-NYC").list_jobs("Apple")
    by = {j.job_id: j for j in jobs}
    assert set(by) == {"200", "300", "400"}
    assert by["300"].remote is True and by["300"].extra["remote_places"] == ["Seattle"]
    assert by["400"].extra["remote_places"] == ["United States"] and by["200"].remote is None
    j = by["200"]
    assert j.url == "https://jobs.apple.com/en-us/details/200/engineering-program-manager"
    assert j.location == "New York City, United States of America"
    fetch_details(j)
    assert "Own schedules." in j.description and "PMP preferred" in j.description


def _google_page(jobs, total=None):
    data = [jobs, None, total if total is not None else len(jobs), 20]
    return f"<script>AF_initDataCallback({{key: 'ds:1', hash: '2', data:{json.dumps(data)}, sideChannel: {{}}}});</script>"


def _google_job(jid, title, loc, note=""):
    return [jid, title, None, [None, "<p>Responsibilities here</p>"], [None, "<p>Minimum qualifications</p>"],
            None, None, "Google", None, [[loc, None]], [None, "<p>About the job</p>"], None, [1795000000, 0],
            None, None, None, None, None, [None, note]]


def test_google_reads_new_york_and_us_remote(fake_http):
    nyc = _google_job("1234", "Program Manager, Finance", "New York, NY, USA")
    remote = _google_job("5678", "Technical Program Manager, Cloud", "Sunnyvale, CA, USA",
                         "Note: you can share your preferred location. In-office locations: Sunnyvale, CA, USA."
                         "Remote location(s): United States.")
    texas = _google_job("4321", "Program Manager, Data Center", "Texas, USA", "Remote location: Texas, USA.")
    office_only = _google_job("9999", "Program Manager, Devices", "Mountain View, CA, USA",
                              "In-office locations: Mountain View, CA, USA.")
    route(fake_http, "jobs/results?location=New%20York", _google_page([nyc]))
    route(fake_http, "jobs/results?location=United%20States", _google_page([remote, office_only, texas]))
    jobs = feed_for("https://www.google.com/about/careers/applications/jobs/results").list_jobs("Google (Alphabet)")
    by = {j.job_id: j for j in jobs}
    j = by["1234"]
    assert j.url.endswith("/results/1234-program-manager-finance") and j.location == "New York, NY, USA"
    assert "About the job" in j.description and "Minimum qualifications" in j.description
    assert by["5678"].remote is True and by["5678"].extra["remote_places"] == ["United States"]
    assert "Remote: United States" in by["5678"].location
    assert by["4321"].extra["remote_places"] == ["Texas, USA"]
    assert by["9999"].remote is None           # in the remote search, but its own note lists no remote location
    assert any("has_remote=true" in c["url"] for c in fake_http.calls)


def test_ibm(fake_http):
    route(fake_http, "www-api.ibm.com/search/api/v2", {"hits": {"total": {"value": 1}, "hits": [{"_source": {
        "title": "Legal Data Program Manager", "url": "https://careers.ibm.com/careers/JobDetail?jobId=138977",
        "description": "Short summary", "field_keyword_17": "Hybrid", "field_keyword_19": "New York, US",
        "field_keyword_05": "United States", "field_text_01": "138977", "dcdate": "2026-11-11"}}]}})
    jobs = feed_for("https://www.ibm.com/careers/search").list_jobs("IBM")
    assert jobs[0].job_id == "138977" and jobs[0].workplace == "hybrid" and jobs[0].location == "New York, US"
    body = fake_http.calls[-1]["json"]
    assert body["post_filter"]["bool"]["must"][0]["term"]["field_keyword_05"] == "United States"


def test_atlassian(fake_http):
    route(fake_http, "atlassian.com/endpoint/careers/listings", [{
        "id": 27339, "title": "Principal Program Manager", "locations": ["New York - United States - New York, NY"],
        "overview": "<p>Overview</p>", "responsibilities": "<p>Run planning</p>", "qualifications": "<p>PMP</p>",
        "portalJobPost": {"updatedDate": "2026-11-09 12:21 PM"}}])
    jobs = feed_for("https://www.atlassian.com/company/careers/all-jobs").list_jobs("Atlassian")
    assert jobs[0].url == "https://www.atlassian.com/company/careers/details/27339"
    assert "Run planning" in jobs[0].description


def test_turbo_stream_decoder():
    arr = [{"_1": 2}, "loaderData", {"_3": 4}, "($locale)/careers", {"_5": 6}, "roles", [7],
           {"_8": 9, "_10": 11, "_12": 13}, "id", "abc", "title", "Program Lead", "locations", [14], "Remote - Americas"]
    root = decode_turbo_stream(arr)
    assert root["loaderData"]["($locale)/careers"]["roles"][0] == {
        "id": "abc", "title": "Program Lead", "locations": ["Remote - Americas"]}


def test_shopify(fake_http):
    arr = [{"_1": 2}, "loaderData", {"_3": 4}, "($locale)/careers", {"_5": 6}, "roles", [7],
           {"_8": 9, "_10": 11, "_12": 13, "_15": 16}, "id", "6cc98ef4", "title", "Senior Program Lead",
           "locations", [14], "Remote - Americas", "href", "/careers/senior-program-lead_6cc98ef4"]
    stream = json.dumps(json.dumps(arr))
    route(fake_http, "shopify.com/careers/search",
          f"<script>window.__reactRouterContext.streamController.enqueue({stream});</script>")
    route(fake_http, "shopify.com/careers/senior-program-lead",
          '<div class="careers-role-copy"><p>Ship the roadmap.</p></div>')
    jobs = feed_for("https://www.shopify.com/careers").list_jobs("Shopify")
    j = jobs[0]
    assert j.url == "https://www.shopify.com/careers/senior-program-lead_6cc98ef4" and j.remote is True
    fetch_details(j)
    assert j.description == "Ship the roadmap."


def test_tesla(fake_http):
    route(fake_http, "tesla.com/cua-api/apps/careers/state", {
        "lookup": {"locations": {"1050": "New York, New York"}},
        "listings": [{"id": "224501", "t": "Program Manager, Energy", "l": "1050"}]})
    route(fake_http, "tesla.com/cua-api/careers/job/224501", {
        "jobDescription": "<p>Lead installs</p>", "jobRequirements": "<p>PMP</p>",
        "location": "New York, New York", "country": "US"})
    jobs = feed_for("https://www.tesla.com/careers/search/").list_jobs("Tesla")
    j = jobs[0]
    assert j.location == "New York, New York" and j.url.endswith("/program-manager-energy-224501")
    fetch_details(j)
    assert "Lead installs" in j.description and j.extra["country"] == "US"


def test_uber(fake_http):
    def page(n):
        return {"totalPages": 2, "totalJobs": 2, "jobs": [{
            "Id": f"30{n}", "Title": f"Program Manager {n}", "Description": "<p>Run ops</p>",
            "Locations": [{"City": "New York", "Country": "United States", "Address": "New York, NY"}],
            "Remote": False, "DisplayDate": "2026-11-18T12:30:49Z",
            "Urls": [{"Url": f"/en/jobs/30{n}/", "IsDefault": True}]}]}
    route(fake_http, "jobs.uber.com/api/jobs/search", paged("page", {1: page(1), 2: page(2)}))
    jobs = feed_for("https://jobs.uber.com/en/jobs/").list_jobs("Uber")
    assert [j.job_id for j in jobs] == ["301", "302"]
    assert jobs[0].url == "https://jobs.uber.com/en/jobs/301/" and jobs[0].extra["country"] == "United States"


COGNIZANT_HTML = """<main><p>Displaying 1 to 2 of 2 matching jobs</p>
<div class="card card-job"><a class="js-view-job" href="/us-en/jobs/00065/program-manager/">Program Manager</a>
 <ul><li class="list-inline-item">Teaneck, New Jersey, United States</li>
     <li class="list-inline-item">Work from Home</li></ul></div>
<div class="card card-job"><a class="js-view-job" href="/us-en/jobs/00066/project-manager/">Project Manager</a>
 <ul><li class="list-inline-item">New York, New York, United States</li></ul></div></main>"""


def test_cognizant(fake_http):
    route(fake_http, "careers.cognizant.com/us-en/jobs/", COGNIZANT_HTML)
    route(fake_http, "careers.cognizant.com/us-en/jobs/00066",
          '<script id="js-job-posting" type="application/ld&#x2B;json">{"@type":"JobPosting",'
          '"description":"<p>Deliver</p>","datePosted":"2026-11-02"}</script>'
          '<ul><li>Location New York / United States</li><li>Work model Hybrid</li></ul>')
    jobs = feed_for("https://careers.cognizant.com/us-en/jobs/").list_jobs("Cognizant")
    assert [j.job_id for j in jobs] == ["00065", "00066"]
    assert jobs[0].remote is True and jobs[1].location == "New York, New York, United States"
    fetch_details(jobs[1])
    assert jobs[1].description == "Deliver" and jobs[1].posted == "2026-11-02" and jobs[1].workplace == "hybrid"


def test_remote_only_counts_where_you_can_work_from():
    import os
    from conftest import ROOT
    from jobscan.filters import LocationFilter
    from jobscan.models import Job
    cfg = json.load(open(os.path.join(ROOT, "config.json")))
    places = LocationFilter(cfg["nyc_area_terms"], cfg["non_us_terms"], cfg["us_terms"], cfg["remote_home_terms"])

    def job(loc, remote=None, country="", where=None):
        j = Job(company="X", source="t", board="b", job_id="1", title="Program Manager", location=loc, remote=remote)
        j.extra["country"] = country
        if where:
            j.extra["remote_places"] = where
        return j
    # remote within certain states: kept only when one of them is home or the whole US
    assert places.verdict(job("Virtual (remote): Virginia", True, "USA", ["Virginia"])) == "reject"
    assert places.verdict(job("Virtual (remote): New Hampshire, New York", True, "USA", ["New Hampshire", "New York"])) == "keep"
    assert places.verdict(job("Texas, USA; Remote: Texas, USA", True, where=["Texas, USA"])) == "reject"
    assert places.verdict(job("Remote: Texas, USA; United States", True, where=["Texas, USA", "United States"])) == "keep"
    assert places.verdict(job("Seattle, United States of America", True, where=["Seattle"])) == "reject"
    assert places.verdict(job("Remote: New Jersey, USA", True, where=["New Jersey, USA"])) == "reject"   # NY residents only
    assert places.verdict(job("Remote: New York, USA", True, where=["New York, USA"])) == "keep"
    # an office in the NYC area is kept whatever the remote rule says
    assert places.verdict(job("New York, NY, USA; Remote: Texas, USA", True, where=["Texas, USA"])) == "keep"
    # remote with no state limits works as before
    assert places.verdict(job("Remote - US", True)) == "keep"
    assert places.verdict(job("Mountain View, CA, USA")) == "reject"
    assert places.verdict(job("Toronto, Ontario, CAN", True, "CAN")) == "reject"


DEEL_SITEMAP = """<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
<url><loc>https://jobs.deel.com/klarna</loc></url>
<url><loc>https://jobs.deel.com/klarna/job-details/aea5b80f-9414-4ec5-bc6a-c118db1a2beb/overview</loc></url>
<url><loc>https://jobs.deel.com/klarna/job-details/63ee736e-dab5-437f-a5e6-beff8c6cd460/overview</loc></url>
<url><loc>https://jobs.deel.com/klarna/job-details/11111111-2222-4333-8444-555555555555/overview</loc></url>
</urlset>"""


def _deel_page(title, city, country, desc):
    jp = {"@context": "https://schema.org/", "@type": "JobPosting", "title": title, "datePosted": "2026-11-10",
          "description": desc, "jobLocation": {"@type": "Place", "address": {"addressLocality": city, "addressCountry": country}}}
    return f'<html><head><script type="application/ld+json">{json.dumps(jp)}</script></head><body></body></html>'


def test_deel_reads_sitemap_and_posting_pages(fake_http):
    route(fake_http, "jobs.deel.com/klarna/sitemap.xml", DEEL_SITEMAP)
    route(fake_http, "job-details/aea5b80f", _deel_page("Senior Program Manager", "New York", "United States", "<p>Run programs</p>"))
    route(fake_http, "job-details/63ee736e", _deel_page("Engineering Manager", "Stockholm", "Sweden", "<p>Lead</p>"))
    route(fake_http, "job-details/11111111", 500)
    f = feed_for("https://jobs.deel.com/job-boards/klarna")
    assert f.system == "Deel" and f.board_key == "klarna"
    jobs = f.list_jobs("Klarna")
    by = {j.job_id: j for j in jobs}
    assert set(by) == {"aea5b80f-9414-4ec5-bc6a-c118db1a2beb", "63ee736e-dab5-437f-a5e6-beff8c6cd460"}
    pm = by["aea5b80f-9414-4ec5-bc6a-c118db1a2beb"]
    assert pm.title == "Senior Program Manager" and pm.location == "New York, United States"
    assert pm.description == "Run programs" and pm.posted == "2026-11-10"
    assert pm.url.endswith("/overview")
    assert jobs.truncated is True            # one page failed, so nothing is marked closed this run
