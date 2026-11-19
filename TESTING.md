# Test checklist

Work through this once after setup, top to bottom. Each step says what to do, what you should see, and what to do if you don't. Tick the boxes as you go.

To start a run: in the repository, open **Actions**, pick the workflow on the left, click **Run workflow**, choose the options, and click the green button. Click the run that appears, then the **scan** (or **discover**) job, to read its log.

---

## A. The code itself

- [ ] **A1. Tests pass on GitHub.** After you upload the code, open *Actions → Tests*.
  - Expect: a green check and `passed` at the end of the log (no failures).
  - If red: copy the last 30 lines of the log and send them to Claude.

## B. Setup

- [ ] **B1. Secrets are in place.** *Settings → Secrets and variables → Actions* lists `SHEET_ID`, `GOOGLE_SERVICE_ACCOUNT_JSON` and `ANTHROPIC_API_KEY`.
- [ ] **B2. The service account can reach the sheet.** Run *Daily job scan* with command **feeds**.
  - Expect: the log lists companies with `OK` and a job count.
  - `HTTP 403` from `sheets.googleapis.com`: the sheet isn't shared with the service account's email as Editor, or the Sheets API isn't enabled in its Google Cloud project.
  - "SHEET_ID is not set": check the secret's name is exactly `SHEET_ID`.
- [ ] **B3. The service account can read your resume.** In the **dry-run** log (step D1), look for `Scoring against Michael Perumal.docx from the Drive baseline folder`.
  - If it says `Couldn't read the resume from Drive (HTTP 403)`: enable the Google Drive API in the service account's Cloud project, and share `Resume › baseline` with the service account's email as Viewer. `HTTP 404` usually means the folder isn't shared yet.

## C. Job feeds (same **feeds** run as B2)

- [ ] **C1. Most feeds answer.** The last line reads `N of M feeds responded`.
  - Expect: at least 265 of the ~274. A handful of failures is normal (a company moved boards).
- [ ] **C2. Spot-check counts.** Pick three companies you know, e.g. **Stripe**, **JPMorgan Chase**, **Visa**, and open their careers pages.
  - Expect: the count in the log is in the same ballpark as the site's total (Workday is capped at 2,000; Oracle at 8,000).
- [ ] **C2b. The new readers (added Nov 18).** In the same log, find each of these and check it says `OK` with a job count roughly like the one shown (counts move daily):
  - Eightfold: Netflix ~440, NetApp ~320, Lockheed Martin, Micron, Qualcomm (US postings, up to 1,500). Microsoft: `OK` or an error. An error such as `HTTP 429` means Microsoft turned the reader away; tell Claude.
  - Radancy: Walt Disney Company ~730, Intuit ~600, ICON ~900, Arm ~570.
  - Jibe: Costco ~19,000, AMD ~1,300, DocuSign ~230.
  - Workday: Cisco, Hewlett Packard Enterprise, Thermo Fisher Scientific, eBay ~290, Snap Inc. ~210, Verizon ~1,260, Wells Fargo ~1,450, Federal Reserve Bank of New York (only the New York Fed's own postings, single digits to a few dozen).
  - Deel: Klarna ~95 (`OK` or an error; this reader couldn't be tried against the live site because your browser's McAfee extension blocks jobs.deel.com, so tell Claude if it errors).
  - Avature: Deloitte, Lenovo. SuccessFactors: Altria ~90. Rippling: Rippling ~690, Reserv ~60. Comeet: Cyera ~230. SmartRecruiters: SAP ~970. Ashby: Monday.com ~130, Surge AI ~35. Greenhouse: Skild AI ~60.
  - Company sites: Amazon (~1,350: the New York count), Apple (~90: New York City), Google (~450: New York), IBM (US, ~480), Atlassian ~265, Shopify ~115, Uber ~810, Cognizant ~2,000. Tesla: `OK` (~8,000) or an error meaning Tesla turned the reader away.
  - Etsy, Meta, Delta Air Lines, Jacobs, Carefull and Elios AI are not listed (no readable feed). That's expected.
- [ ] **C2c. Remote roles at Amazon, Apple and Google.** Run *Daily job scan* with command **dry-run** and company **Amazon**, then **Apple**, then **Google (Alphabet)**.
  - Expect: `N postings, X title matches, Y new`, with N above the New York count in C2b (Amazon about 1,350 + 1,600 from the nationwide title searches; Apple about 90 + 40; Google about 450 + 30).
  - Every role in the summary is in the New York area, or remote from New York or anywhere in the US. Remote ones show it in the location: `Virtual (remote): New York` (Amazon), `Remote: United States` or a list including New York (Google), New York City with Work mode Remote (Apple).
  - A role you see that's remote only from another state (say `Virtual (remote): Virginia` or `Remote: Texas, USA`) means the state rule went wrong: send Claude the step number and the role.
  - There may be no remote roles at all on a given day; on Nov 19 there were 1 (Amazon), 5 (Apple, all NYC) and 3 (Google), none of them program or project roles. To see the state rule working, compare with the sites' own remote filters.
- [ ] **C2d. IBM cards say they're rough.** After the first run, any IBM card shows the flag "Scored from a short summary … check it before trusting the fit".
- [ ] **C3. Note the failures.** For each `ERR` line, open the company's careers URL from the sheet. If the page moved, paste the new URL into the sheet; if the company switched systems, update *Hiring system* too.

## D. A dry run (nothing saved)

- [ ] **D1.** Run *Daily job scan* with command **dry-run** and company **Stripe** (or any Greenhouse company with NYC jobs).
  - Expect in the log: `Reading 1 job feeds`, then `N postings, X title matches, Y new`, then a summary with fit scores and "Why / Gaps / Lead with" lines.
  - No "Offline estimate" notes. If you see them, `ANTHROPIC_API_KEY` is missing or misnamed. `HTTP 401` means the key is wrong; a billing message means the API account needs a payment method.
- [ ] **D2. Judge the scores.** Open three of the listed postings. An ERP/finance-systems program role should score near the top; a generic engineering PM role lower. If they feel off, tell Claude which postings and what score you'd give.

## E. The first real run

Decide first: fill the dashboard with everything open right now (default; up to 1,200 postings scored, under $1), or only with postings from tomorrow on? For the second, run **seed** once before E1.

- [ ] **E1.** Run *Daily job scan* with command **run** (company empty).
  - Expect: about 10–30 minutes the first time, a green run, and log lines `Added N jobs to the dashboard (Jobs tab).` and `Done in …`.
- [ ] **E2. The sheet filled in.** Open the sheet:
  - **Jobs** has rows with Company, Title, Fit, Why it fits, Link; Status is empty. No row should be for a job with heavy travel or fully onsite work.
  - **Network** has 494 rows (your connections).
  - **Scan log** has one row: companies read, feeds that failed, jobs added. Notes should not mention "Couldn't read the resume from Drive".
- [ ] **E3. Files were saved.** The repository now has `data/seen.json` and `reports/<date>.md`, committed by `job-scanner`.

## F. The dashboard

Open **Job Search Dashboard** from your artifacts on claude.ai.

- [ ] **F1. It loads your data.** Allow Google Sheets when claude.ai asks (and Claude, the first time you draft a referral message).
  - Expect: the line under the title shows the last scan time, companies read, jobs added, and "494 contacts at … of your companies". The four tiles show counts; the tabs show the same counts.
  - If a banner says a connector isn't connected or needs reconnecting, fix it in claude.ai *Settings → Connectors*, then press **Refresh**.
- [ ] **F2. Referral opportunities are right.** Each card in that tab lists people you know at the company. Spot-check two names against the Network tab.
- [ ] **F2b. Duplicates are merged.** Look for a card with a grey "N postings" tag (common at Workday and Oracle companies such as JPMorgan Chase or Visa). It lists "Also posted for" with a link per location. In the Jobs tab, the matching rows share the same Fit.
- [ ] **F3. Posting links work.** On three cards across Referral opportunities and Apply now, press **Open job posting**. Each opens that job's own page (not a careers home page) in a new tab.
- [ ] **F4. Mark applied.** On any job press **Mark applied**.
  - Expect: it leaves the list at once and a toast offers Undo. In the sheet, that row's Status reads `Applied` with today's date. It shows under **My applications**.
  - Press **Undo** on the next one you try: the job comes back and the sheet's Status clears.
- [ ] **F5. Not interested.** Press it on a job you'd skip. It moves to the **Not interested** tab; *Move back to my lists* brings it back.
- [ ] **F6. My applications.** Change a stage to *Interviewing* and type a note, then click elsewhere. Both show in the sheet (Status and Notes columns) after a few seconds. Paste any Drive link into that job's *Resume used* cell in the sheet, press **Refresh**, and it shows as "Open" in the table.
- [ ] **F7. Log an application by link.** Press **Log an application** at the top. The page switches to My applications with the cursor in the link box.
  - Paste the link of a job you applied to that isn't on the dashboard (a Greenhouse, Workday or Ashby link from a company in your sheet works best). Expect the company to fill in from your Companies tab and, for most Workday, Amazon and Apple links, a title guessed from the link. Fix either if needed, set the date, press **Log it**. It appears in the table, and as a new row at the bottom of the Jobs tab with your link and Status `Applied`.
  - Now paste the link of a job that *is* in Apply now (open it with **Open job posting** and copy the address from the browser). The note under the box says it's already in Apply now; **Log it** moves that card to My applications with the date you chose, and no new row is added to the Jobs tab.
  - Paste the first link again: the note says you've already logged it.
- [ ] **F7b. The scanner picks up a job you logged.** Only when it happens: if you logged a job by link before the scanner found it, a later Scan log row's notes say "1 job you logged yourself matched to the scan", and your row in the Jobs tab gains a Fit score and location while keeping your title and link. The job never shows in Apply now.
- [ ] **F7c. Export links.** On the **Apply now** tile press **Export links**. A panel lists the links, highest fit first.
  - Switch to *Title, company and link*, then *Table*. Press **Copy**, paste into an empty Google Sheet: the table lands in separate columns (Company, Title, Location, Work mode, Fit, Pay, Stage, Date, Link, Other postings).
  - Press **Download CSV** and accept the prompt: a file named like `apply-now-2026-11-18.csv` is saved. (If downloads aren't available in your app, the button disappears after the first try; use Copy.)
  - In the Apply now list, type a company in the search box: the list's button reads "Export these links (N)" and exports only what's shown.
- [ ] **F8. Referral note.** Press **Ask for a referral**, pick a contact, optionally say how you know them, press **Draft the message**. Edit, **Copy message**, and open their LinkedIn profile from the link. Nothing is sent from the page.
  - Press **I sent it**. The card now shows "Asked <name> today", the contact shows "asked", and the sheet's *Referral asked* column reads `<name> (<date>)`.
  - Open it again: the panel lists the earlier ask and preselects someone you haven't asked. **I already asked them** logs an ask you made some other way.
  - To test the reminder without waiting a week, change that date in the sheet to 8 days ago and press **Refresh**: the card should say "Follow up, or apply without the referral?" and the Referral opportunities tile should count it.
- [ ] **F8b. Application follow-ups.** In the sheet, set one Applied job's *Status date* to 11 days ago and press **Refresh**. In My applications that row turns amber with "No update in 11 days. Follow up?" and moves to the top; the Applications tile says "1 needs a follow-up". Change its stage to *Interviewing* and the flag clears.
- [ ] **F9. Phone.** Open the dashboard in the Claude app on your phone. Cards stack into one column and the buttons wrap under each card.

## G. The next morning (automatic)

- [ ] **G1.** Without doing anything, a new Scan log row appears around 6:20–7:00 AM New York time, and new jobs carry a green **New** chip.
  - If no row: open *Actions → Daily job scan*. No run at all: GitHub sometimes delays scheduled runs. A red run: read its log.
- [ ] **G2. No repeats.** Jobs you marked yesterday don't come back, and nothing appears twice in the Jobs tab.
- [ ] **G3. Closed postings drop off.** After a few days, some rows in the Jobs tab show `Closed <date>` in the Posting column, and those jobs no longer appear on the dashboard. Open one of their links to confirm the posting is really gone. The Scan log notes say "N postings closed".
- [ ] **G4. Stale-scan warning.** Only if a run fails or is skipped: the dashboard shows "The scanner hasn't run since…" once the last scan is more than 36 hours old.

## H. Discovery (Sundays, or run it now)

- [ ] **H1.** Run *Weekly feed discovery* with limit **25** for a quick test. Expect a green run and new `reports/discovery-<date>.md` and `reports/discovery-latest.csv`.
- [ ] **H2.** Open the report. Under "Please confirm", open each link and make sure it's the right company. Copy confirmed rows from `discovery-latest.csv` into the Companies tab.
- [ ] **H3.** Run it again with the limit empty to check everything (up to an hour the first time).

---

If anything doesn't match what you see, send Claude the step number with the relevant part of the log, sheet or screen.
