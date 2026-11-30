# Gated reports

## What it does

Reports live at `wusoolcapital.com/reports/<slug>`. A new reader sees the
free part the editor set, the first page by default. They confirm their email
with a 6-digit code, then get the full report and a PDF. Only confirmed
readers become leads.

## How it works

![How a reader unlocks a report](../.gitbook/assets/report-unlock.svg)

1. **`GET /reports/{slug}`** returns the stored report's preview to a new
   reader, or the whole report to a returning one. The preview is cut between
   block elements, never mid-tag, and never sends the rest to a new reader.
2. **`POST /reports/{slug}/unlock`** takes name, email, an optional
   organization and the Privacy Policy tick, and emails a one-time code
   through SES. Nothing is recorded yet, so a mistyped address never becomes
   a lead.
3. **`POST /reports/{slug}/unlock/verify`** checks the code. On a match it
   records the reader through the
   [write contract](lead-tools.md#the-write-contract), returns the whole
   report, and sets a reader cookie.
4. **`GET /reports/{slug}/pdf`** redirects to the report's PDF in Sanity. The
   PDF is printed to A4 once per report version at publish, so a download never
   starts Chromium. It returns 403 without a reader cookie, and 503 while the
   PDF isn't ready.

An **interactive** report adds `interactive_url` to steps 1 and 3. It is the
Sanity CDN URL of the report's HTML file, next to the whole stored report. The
browser fetches that file and runs it in a sandboxed frame with no access to the
page. If that fails, the stored copy stays. A locked reader never receives the
URL. The PDF is printed from the stored copy.

A returning reader skips the form. Their first visit to a different report
records one more run, so every report a person reads becomes one activity.

## Codes

- A code lasts 10 minutes and allows five guesses. A wrong code returns 400;
  an expired, used, or unknown one returns 410.
- One inbox gets at most three codes per 10 minutes. Plus-addressing and
  Gmail dots count as the same inbox.
- Pending codes are held in memory, because one container runs. A deploy
  drops codes in flight, and those readers request a new one.
- The code comes from "Wusool Capital" `<reports@wusoolcapital.com>`
  (`LEAD_MAGNET_REPORT_CODE_EMAIL_FROM`), with replies going to the contact
  inbox. It carries a plain-text part beside the HTML. SES sends it with
  `mail.wusoolcapital.com` as its return address, so SPF and DKIM both align
  for DMARC.
- The emailed code can be switched off by a server setting. The form then
  opens the report straight away and records the reader.

## CRM records

A reader becomes an organization (only if they gave one) and a person, with
no role and no deal. An existing organization is linked, not changed. Report
readers get no confirmation or team emails.

## Limits and failure behavior

- Page views and PDF downloads each have a per-IP hourly limit.
- Reports are cached for 5 minutes per process, up to 512 slugs, including
  misses.
- A report that hasn't been rendered yet returns 404, and so does every
  `/reports` route when Sanity isn't configured.
- The PDF is printed in the publish sync, under the renderer's one-at-a-time
  lock and a 120-second cap. It is stored in Sanity as `renderedPdf`.
- A failed print is logged (`insights_report_pdf_failed`) and doesn't hold
  back the report. Its sync job stays pending, so the sweeper prints it again
  without rendering again, within the same three attempts.
- Reports published before this change get their PDF from
  `server/app/modules/lead_magnets/scripts/backfill_report_pdfs.py`.

## Who read what

Every reader's first access to each report is one `tool_runs` row with the
report in its payload. Repeat visits to the same report aren't recorded. The
module README has a ready-made query.

The Toolkit also sends three events to PostHog, so the team can see reads
without SQL:

- `report_code_requested`: the form was sent and a code emailed. It's sent
  even if the code is never typed in, and creates no person in PostHog.
- `report_unlocked`: the report opened. It sets the reader's name, email and
  company on their PostHog person.
- `report_viewed`: a returning reader opened the report or its PDF. It's sent
  on every visit, with `format` set to `html` or `pdf`.

Each event names the report (`slug`, `report_title`). Look under **Activity**
for the events and **Persons** for each reader. Break an insight down by
`report_title` to count reads per report.

These events name the reader only if they accepted tracking on the website
banner. A reader who declined, or never chose, is counted anonymously: the
report and the format, with no name, email or company. Later visits follow the
choice made when they unlocked.

When the email code is off, nobody has proved the address, so no person is
created or edited. A deletion request also needs the reader deleted in
PostHog, not only in Attio and Postgres.

## Code

`server/app/modules/lead_magnets`: the `insights_report` folders under
`domain`, `application`, and `api`, and `static/report`.
