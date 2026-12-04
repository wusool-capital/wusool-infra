# Referral form

## What it does

The form on wusoolcapital.com/refer lets someone register as a referral
partner or introduce a business. `POST /refer` stores each submission and
sends two emails. No AI is used.

## How it works

Each submission is one `tool_runs` row with `tool = 'refer'`. Nothing else
is written: no Attio record, deal or activity, and no new table. A referrer
is not a seller, so the row never reaches the seller write.

| Field | Notes |
| --- | --- |
| `submission_id` | Created once per page load; a repeat returns the same row |
| `source` | The button used: `refer-hero`, `refer-calculator` or `refer-closing` |
| `type` | `register` or `introduce` |
| `name`, `firm`, `email`, `phone` | Required |
| `notes` | Optional |
| `owner_consent` | Must be true when `type` is `introduce` |
| `privacy` | Must be true |

The submitter gets a confirmation, with its own copy for each type and a
Book a Call link to the seller calendar. The team gets a notice with the form details and page
source, sent to the `LEAD_MAGNET_EMAIL_TO` list shared by every tool.

`refer` is also a PostHog lead tool, so each submission counts as a
`lead_submitted` event.

## Moving to the new schema

The row's keys map one to one onto the new intake tables. Backfill by
selecting `tool_runs` rows where `tool = 'refer'`.
