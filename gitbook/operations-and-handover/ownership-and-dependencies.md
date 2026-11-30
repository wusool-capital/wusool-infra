# Ownership and service dependencies

The repository defines technical boundaries but doesn't name the people
accountable for them. Fill in the owner and billing columns during handover,
and keep them current in the client's operations register.

## Systems

| System | Responsibility | Client owner |
| --- | --- | --- |
| GitHub and Actions | Source control, checks, deployment and release history | Unassigned |
| AWS infrastructure | Network, compute, RDS, ECR, Systems Manager, logs, alarms, secrets | Unassigned |
| Toolkit application | Slack commands, matching, enrichment, discovery, lead tools, reports | Unassigned |
| PostgreSQL and CRM sync | Schema, migrations, webhook and nightly reconciliation | Unassigned |
| Attio | CRM structure, data quality, users, webhooks | Unassigned |
| Google Workspace access | The service account, its delegation grant, the mailbox list, and the Google Cloud project | Unassigned |
| Slack | Toolkit app, workspace access, alerts channel | Unassigned |
| Sanity (Wusool Website project) | Website content, including reports and articles; editors; webhooks | Unassigned |
| Website (`wusool-website`) | The website, its Studio, and its deploys to Cloudflare | Unassigned |
| PostHog | Report access analytics, project access, the data processing agreement | Unassigned |
| Cloudflare | Public DNS for service hostnames, and the website's hosting | Unassigned |
| WusoolScribe | Desktop releases, update feed, signing key, CRM submission | Unassigned |

## Paid and external services

Billing owners and plans aren't recorded in the repository unless stated.

| Service | Used for | Plan or billing |
| --- | --- | --- |
| AWS (EC2, RDS, S3, CloudFront, SES, SNS, Chatbot, GuardDuty, Security Hub) | All hosting, email, alerts, and security monitoring | Unknown |
| Amazon Bedrock | AI for matching, discrepancy checks, enrichment, summaries, and the lead tools | Billed through AWS |
| Attio | CRM of record | Unknown |
| Sanity | Website content, including reports and articles | Free plan |
| PostHog (EU Cloud) | Who requested, unlocked and read each report. Receives reader names and emails | Free tier, 1M events a month. Set a billing limit |
| Google Cloud (Places, Geocoding) | Seller discovery | Unknown |
| Google Workspace (Gmail and Calendar APIs) | Reading team mailbox and calendar metadata for the interactions engine | Unknown |
| Firecrawl | Web search for enrichment and Valuation | Unknown |
| Diffbot | Structured company data | Free tier, 10,000 credits a month |
| People Data Labs | Structured company data | Free tier, 100 lookups a month |
| Apify (HarvestAPI actors) | LinkedIn company pages and posts for enrichment (profiles built, not used) | Pay per use. Free plan: $5 credit a month. Set a monthly spend cap |
| Slack | Toolkit bot and alerts | Unknown |
| Cloudflare | DNS and website hosting (Workers) | Unknown |
| GitHub | Source control and Actions | Unknown |

## Dependency map

See the infrastructure diagram on
[Platform architecture](../technical-documentation/technical.md#infrastructure-at-a-glance).

An incident owner should follow the first failed boundary:

- Failed Slack commands while the Toolkit is healthy: start with Slack
  request routing.
- Toolkit database errors: start with RDS reachability and credentials.
- Missing CRM updates: start with the webhook, the nightly run, and
  reconciliation.
- A page not updating after a publish: start with the website's CI run on `main`.
- A report's gated copy or PDF not updating: start with the Sanity webhook and
  the Toolkit's sync logs.

## Handover checklist

- Assign a primary and backup owner for every system.
- Record the access-request and emergency-contact route outside these public
  pages.
- Confirm billing and renewal ownership for every service above.
- Confirm alert recipients and how quickly alerts must be acknowledged.
- Confirm where incident, change, recovery-test, and reconciliation records
  are kept.
- Remove departing suppliers and staff from every system, and rotate shared
  credentials, including the desktop API key and the Scribe signing key.

**Expected outcome:** an incident can be routed to a named person and supplier
without relying on the original delivery team.
