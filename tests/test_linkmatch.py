from conftest import fixture  # noqa: F401  (sets up the import path)

from jobscan.linkmatch import link_info, same_job


def test_same_posting_on_different_hosts_and_with_tracking():
    assert same_job("Acme", "https://boards.greenhouse.io/acme/jobs/4567890?gh_src=x",
                    "Acme Corp", "https://job-boards.greenhouse.io/acme/jobs/4567890")
    assert same_job("Acme", "https://www.acme.com/careers/job?gh_jid=4567890",
                    "Acme Corp", "https://job-boards.greenhouse.io/acme/jobs/4567890")
    assert same_job("Wells Fargo",
                    "https://wd1.myworkdaysite.com/en-US/recruiting/wf/WellsFargoJobs/job/New-York-NY/Sr-PM_R-412345?utm=1",
                    "Wells Fargo", "https://wd1.myworkdaysite.com/recruiting/wf/WellsFargoJobs/job/New-York-NY/Sr-PM_R-412345")


def test_zip_codes_and_other_companies_do_not_match():
    a = "https://careers.altria.com/job/Richmond-Program-Manager-VA-23219/1145443500-en_US"
    b = "https://careers.altria.com/job/Richmond-Project-Lead-VA-23219/1145443777-en_US"
    assert not same_job("Altria", a, "Altria", b)
    assert same_job("Altria", a + "/", "Altria", a)
    assert not same_job("Beta", "https://beta.com/jobs/4567890", "Acme Corp", "https://job-boards.greenhouse.io/acme/jobs/4567890")


def test_ids():
    assert link_info("https://wd1.myworkdaysite.com/recruiting/wf/x/job/NY/Senior-PM_R-412345")["ids"] == {"r412345"}
    assert link_info("https://www.tesla.com/careers/search/job/program-manager-energy-224501")["ids"] == {"224501"}
    assert link_info("https://jobs.ashbyhq.com/monday.com/ec17200a-4310-4a4d-b6dc-f7639c55087e")["ids"] == \
        {"ec17200a43104a4db6dcf7639c55087e"}
    assert link_info("") is None


def test_shared_hosts_only_match_within_one_board():
    snap = "https://wd1.myworkdaysite.com/recruiting/snapchat/snap/job/NY/PM_R0047179"
    wf = "https://wd1.myworkdaysite.com/recruiting/wf/WellsFargoJobs/job/NY/PM_R0047179"
    assert not same_job("Snap Inc.", snap, "Wells Fargo", wf)
    assert same_job("", snap, "Snap Inc.", snap.replace("/NY/", "/New-York/"))
