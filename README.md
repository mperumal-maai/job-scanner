# Job scanner and dashboard

Every morning the scanner reads the job boards of the companies in your **Approved employers** Google Sheet, keeps the postings that match your target titles and locations, has Claude score each new one against your resume, and adds the good ones to the sheet's **Jobs** tab. Your **Job Search Dashboard** on claude.ai reads that tab and turns it into a to-do list:

| Dashboard section | What's in it |
|---|---|
| **Referral opportunities** | Good matches at companies where you have LinkedIn connections. Each card has an **Open job posting** button, lists who you know there, and can draft a short referral message to the person you pick (you send it yourself). Log each ask; after 7 days with no reply the card reminds you to follow up or apply without the referral. |
| **Apply now** | Good matches with no one in your network there yet, highest fit first, each with an **Open job posting** button. |
| **My applications** | Everything you marked applied or logged by hand, with a stage (Applied, Interviewing, Offer, Closed), notes, and the resume you used if you paste its link into the sheet. Applications still at "Applied" after 10 days are flagged for a follow-up and listed first. To log a job you found yourself, paste its link: the company and title fill in where they can be worked out from the link. |
| **Not interested** | Jobs you passed on, with a way to bring one back. |

"Mark applied" and "Not interested" write to the Jobs tab (Status and Status date columns), so a job you've handled never shows in your lists again, and the scanner never re-adds it. A few more things keep the lists clean:

- **One card per role.** When a company posts the same role several times (usually once per city), the dashboard shows one card listing every location, with a link to each posting. Marking it applied or not interested covers all of them, and a later re-post of a role you've handled stays hidden. The scanner scores a role once and reuses that score for its duplicates, so they cost nothing extra.
- **Taken-down postings drop off.** When a posting is missing from its company's feed on two scans in a row, the scanner writes "Closed <date>" in the Posting column and the dashboard stops showing it. A feed that failed, or a very large board that was cut off at its size limit, never closes anything.
- **Jobs you log yourself stay handled.** If you log an application with the posting's link before the scanner finds it, the dashboard recognises the posting by its link (tracking codes, a different site address or a locale in the link don't matter; a shared job number at the same company does), so it never shows in Apply now. When the scanner does find it, it fills in the fit score and details on your row instead of adding a second one.
- **Export links.** Every summary tile and every list has **Export links**: copy the links (or title, company and link, or a table that pastes into a spreadsheet as columns), or download a CSV.
- **A warning if the scanner stops.** If the last scan is more than 36 hours old, a banner says so and tells you where to look in GitHub.

```
GitHub Actions, daily                 Google Sheet                         Dashboard (claude.ai)
Read job feeds → filter → score  ──►  Jobs, Network, Scan log      ◄──►  reads jobs, writes status,
with Claude Haiku                                                         drafts referral messages
```

## What it reads

274 of the included companies have a readable feed (Nov 19).

| Hiring system | How | Companies |
|---|---|---|
| Greenhouse, Lever, Ashby | Public job-board APIs | 198 |
| Workday | The JSON endpoints the career site itself uses (Cisco, HPE and Thermo Fisher's Phenom sites sit on Workday) | 37 |
| Oracle Recruiting Cloud | Same, including vanity domains (careers.oracle.com, Dell, TI, Honeywell) | 6 |
| Eightfold | The site's own search API (Netflix, Microsoft, Lockheed Martin, Micron, NetApp, Qualcomm) | 6 |
| SmartRecruiters | Public postings API (includes SAP) | 4 |
| Radancy (TalentBrew) | The site's results feed (Disney, Intuit, ICON, Arm) | 4 |
| Jibe | The site's job API (Costco, AMD, DocuSign) | 3 |
| Avature | The site's keyword search for program, project, PMO, transformation and implementation roles (Deloitte, Lenovo) | 2 |
| Rippling, Comeet, SuccessFactors | Public board APIs (Rippling, Reserv, Cyera, Altria) | 4 |
| Deel | The board's public sitemap, then each posting page (Klarna) | 1 |
| Company sites | The search API each site uses: Amazon, Apple and Google (all New York postings plus US remote roles, below), IBM (US), Atlassian, Shopify, Tesla, Uber, Cognizant | 9 |
| Not readable | Etsy, Meta, Delta and Jacobs block automated readers; Carefull posts only on LinkedIn; Elios AI's page hasn't been checked | 6 |
| "To find" rows | The weekly **discovery** job looks for a feed and uses it automatically when it's sure | ~450 |

Sites that block readers have "(blocked)" in their *Hiring system* cell, which tells the scanner to skip them; delete that word to try one again. Sites on a company's own domain (Jibe, Radancy, SuccessFactors, Avature, and Eightfold with `?domain=` in the URL) are recognised from the *Hiring system* column, so keep it accurate.

**Amazon, Apple and Google** are too big to read whole, so each gets two kinds of search: every New York posting, and a US-wide search for remote work (Amazon: a nationwide search for each of your kinds of title, set in `jobscan/sources/_web.py`; Apple: its "Home Office" filter; Google: its "remote eligible" filter).

Their remote roles are almost always **remote within certain states**: Amazon's "Virtual Location - Virginia", Apple's home office tied to a city, Google's "Remote location: Texas, USA". The scanner keeps one only when it can be done from New York or from anywhere in the US (`remote_home_terms` in `config.json`; add `"new jersey"` or `"connecticut"` there if you'd live in either). Expect few: on Nov 19, 12 of Amazon's roles with your kinds of title were virtual, 1 of them open to New York; 33 Google roles were remote eligible, 3 of them open to New York or the whole US (all security roles); Apple's 41 home-office roles were tied to cities, 5 of them New York City. The same rule applies to any posting that names the states it can be done from remotely.

Boards are read whole, newest first (keyword search on most systems matches job descriptions, not titles, so it misses and over-matches). Very large boards are capped: Workday 2,000, Costco 2,000 (Jibe), Eightfold 1,500 US postings, Radancy 3,000, Uber 1,500, SmartRecruiters 6,000, Oracle 8,000, Amazon 3,000 per search, Apple 800 per search, Google 1,200 remote. A board that hits its cap is never used to mark postings closed. IBM's job pages block readers, so IBM postings are scored from the short summary in IBM's search results, and their cards say so. Tesla and Microsoft may turn readers away; the Scan log will show it if they do.

## How a posting is judged

1. **Title** must match a pattern in `config.json` (`title_include`) or a title from the sheet's *Target titles* row, and not match `title_exclude` (interns, co-ops, construction/clinical/electrical PMs, etc.).
2. **Location** must be in the NYC metro (`nyc_area_terms`, including Long Island, Westchester, north Jersey and Stamford) or remote in the US. Postings that say "3 Locations" or just "United States" are checked again after the full posting is read, and Claude has the final say.
3. **Claude** (Haiku 5.5) reads the posting, your Search profile and your resume, and returns a fit score from 1 to 10, why it fits, the gaps, and what to lead with. The resume is read fresh each run from `Resume › baseline` in your Drive (the newest Word file there, currently Michael Perumal.docx), with your address, phone and email removed before anything is sent to Claude. If Drive can't be read, the scanner uses the copy in `profile/resume.md` and notes that in the Scan log.
4. **Your rules** are applied in code:
   - Pay listed below your floor ($180,000 from the sheet): fit drops by 2 and a flag says so. No pay listed: no penalty.
   - Travel over your limit (40%), fully onsite, or a location outside your area: ruled out and kept off the dashboard (still listed in that run's report in `reports/`).
   - Active clearance required at hire: flagged, not ruled out.
5. Jobs scoring **6 or more** that no rule ruled out go to the Jobs tab (change `min_fit_to_show` in `config.json`).

Each posting is scored once. The scanner remembers what it has seen in `data/seen.json` and skips any key already on the Jobs tab.

## Your network

`data/network.csv` holds the 494 LinkedIn connections (from your export of Nov 16) who work at 262 companies on your list, matched to the names in your Companies tab, including merged brands (GroupM and WPP Media count as WPP, NYC agencies as New York City government, and so on). Email addresses were left out. The scanner copies it into the **Network** tab on its first run; after that the tab is yours to edit: add people you know who aren't on LinkedIn, or remove anyone. The dashboard matches each job's company against column A.

## Setup (about 30 minutes)

### 1. Put the code in a private GitHub repository

Create an empty **private** repository on GitHub (for example `job-scanner`), then either ask Claude to push the code to it, or upload the files yourself (*Add file → Upload files*). If you upload by hand, make sure the hidden `.github` folder goes too: it holds the schedules. On a Mac, press **Cmd + Shift + .** in Finder to show hidden folders.

Keep the repository private: your resume text, your network list and the daily reports are in it.

### 2. Give the scanner its own Google login (a service account)

The scanner writes jobs into your sheet, so it needs edit access without your password:

1. Go to [console.cloud.google.com](https://console.cloud.google.com), create a project (any name), and enable the **Google Sheets API** and the **Google Drive API** for it.
2. *IAM & Admin → Service accounts → Create service account*. Any name; no roles needed.
3. Open the new account → *Keys → Add key → Create new key → JSON*. A `.json` file downloads.
4. In your sheet, *Share* it with the service account's email (it ends in `iam.gserviceaccount.com`) as **Editor**. Then in Drive, share the `Resume › baseline` folder with the same email as **Viewer**, so the scanner always scores against your current resume. Nothing else is shared.
5. In step 3 below, paste the whole contents of the `.json` file as the `GOOGLE_SERVICE_ACCOUNT_JSON` secret, then delete the file from your computer.

### 3. Add the secrets

In the repository: *Settings → Secrets and variables → Actions → New repository secret*. You enter these yourself; they never go in the code.

| Secret | What to put in it |
|---|---|
| `SHEET_ID` | `1Ev9khN3h2Psvy0iEP7PqVvZ_CGa5SPXm97Kej5fVNek` |
| `GOOGLE_SERVICE_ACCOUNT_JSON` | The whole contents of the key file from step 2 |
| `ANTHROPIC_API_KEY` | A key from [platform.claude.com](https://platform.claude.com) → API keys (add a payment method and, if you like, a monthly spend limit) |

### 4. Run it once by hand

*Actions → Daily job scan → Run workflow*, and work through [TESTING.md](TESTING.md). In short: `feeds` first, then `dry-run`, then `run`, then open the dashboard.

After that it runs by itself every morning at about 6:20 AM New York time (7:20 in summer). Discovery runs on Sunday mornings.

### 5. Open the dashboard

Open **Job Search Dashboard** from your artifacts on claude.ai. The first time, claude.ai asks you to let it use Google Sheets (to read jobs and save status) and Claude (only when you draft a referral message). Those calls use your own Google and Claude accounts; nothing goes anywhere else. A copy of the page is in `dashboard.html` here for reference.

## Day to day

- **Every morning:** open the dashboard. Work the Referral opportunities first, then Apply now. **Open job posting** takes you straight to the application page. Mark each job Applied or Not interested so the lists stay short.
- **Asking for a referral:** press *Ask for a referral*, pick the person, optionally say how you know them, and Claude drafts a short LinkedIn message. Edit it, copy it, and send it from LinkedIn.
- **Tracking the resume you sent:** paste its Drive link into the *Resume used* column of the Jobs tab; it shows in My applications.
- **Applied somewhere the scanner didn't find:** press **Log an application** (top of the page), paste the posting's link, check the company and title it fills in, and press **Log it**. If the link is a job already on your dashboard, it's simply marked applied. Either way the scanner won't show it to you again.
- **Sharing or saving a list:** press **Export links** on a tile or a list (a list's export follows its search box and filters). Copy, or download a CSV.
- **Add or drop a company:** edit the Companies tab. Set *Include* to *No* to pause one.
- **Change titles, salary floor or travel limit:** edit the Search profile tab.
- **Update your resume:** just replace the file in `Resume › baseline` in Drive; the next scan uses it. (`profile/resume.md` is only the fallback copy.)
- **Refresh your network:** after a new LinkedIn export, either edit the Network tab directly or ask Claude to rebuild `data/network.csv`; to reload it, clear the Network tab below the header row.
- **Discovery finds:** each Sunday's `reports/discovery-latest.csv` lists feeds it found. High-confidence ones are used automatically; copy rows into the Companies tab to make them permanent, and check the "please confirm" ones by opening the link.
- **Scan history:** the Scan log tab has one row per run (companies read, feeds that failed, jobs added, Claude usage). `reports/` in the repository has a Markdown summary of each run.
- **Skip the first-day backlog:** run the workflow once with `seed`. Everything open today is marked as seen without being scored, so the dashboard only fills with newer postings.
- **Change the schedule:** edit the `cron` line in `.github/workflows/daily.yml` (times are UTC).

Tuning knobs in `config.json`:

| Setting | Default | Meaning |
|---|---|---|
| `min_fit_to_show` | 6 | Lowest score that goes to the dashboard |
| `strong_fit` | 8 | Score counted as "strong" |
| `max_scored_per_run` | 300 | Daily cap on Claude calls; extras roll over to the next day |
| `max_scored_first_run` | 1200 | Cap for the very first run |
| `close_after_missed_scans` | 2 | Scans a posting must be missing before it's marked closed |
| `resume_folder_id` | baseline folder | Drive folder the resume is read from |
| `description_chars` | 7000 | How much of each posting Claude reads when scoring |
| `title_include` / `title_exclude` | | Regular expressions for titles |
| `nyc_area_terms` | | Places that count as the NYC area |

## Cost

- **Scanner:** Claude Haiku 5.5 is $0.10 per million input tokens and $0.50 per million output tokens. Scoring one posting uses about 4,500 tokens in and 250 out, roughly **$0.0006 per posting**: about 3 cents on a typical day, under $1 for the first run.
- **Dashboard:** referral-message drafts run on your own claude.ai plan, like any chat.
- **GitHub Actions:** a daily run takes roughly 5–15 minutes, within the free monthly minutes GitHub includes for private repositories.

## Running it on your own computer (optional)

```bash
pip install -r requirements.txt -r requirements-dev.txt
python -m pytest -q                          # offline tests, no internet needed
export SHEET_ID=1Ev9khN3h2Psvy0iEP7PqVvZ_CGa5SPXm97Kej5fVNek
export GOOGLE_SERVICE_ACCOUNT_JSON="$(cat key.json)"
python -m jobscan feeds --limit 10           # check ten feeds respond
python -m jobscan dry-run --company "Stripe" # one company, nothing saved
```

Without `ANTHROPIC_API_KEY` a dry run uses a rough keyword estimate instead of Claude, marked "Offline estimate".

## Files

| Path | What it is |
|---|---|
| `jobscan/sources/` | One reader per hiring system |
| `jobscan/filters.py` | Title and location rules |
| `jobscan/linkmatch.py` | Tells when two posting links are the same job (the dashboard uses the same rules) |
| `jobscan/scoring.py` | Claude prompt and your hard rules |
| `jobscan/sheet.py`, `jobscan/sheet_out.py` | Reading the sheet; writing Jobs, Network and Scan log |
| `jobscan/resume_source.py` | Reads your resume from the Drive baseline folder |
| `jobscan/discover.py` | Weekly search for feeds of "To find" companies |
| `jobscan/main.py` | The commands: `run`, `dry-run`, `seed`, `feeds`, `discover` |
| `dashboard.html` | A copy of the dashboard page published on claude.ai |
| `profile/resume.md` | Fallback copy of your resume, used only if Drive can't be read |
| `data/network.csv` | Your LinkedIn connections at companies on your list |
| `data/seen.json` | Postings already handled (written by the workflow) |
| `data/discovered.json` | Feeds found by discovery |
| `reports/` | Run summaries and discovery reports |
