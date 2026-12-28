# Campaign Manager — Python Edition

This repository is the **only migration target**. The original Next.js repository `Rahul-17personal/campaign-manager` is a read-only behavioral reference and must not be modified.

## Migration state

The Python application now includes the complete first migration pass for campaign operations: account-first discovery, contact selection, campaign lifecycle, scheduled email cadence, delivery recovery, integration activity, reports, SQL migrations and a separate worker process.

Implemented:
- Python-rendered UI with FastAPI + Jinja2 + static JavaScript/CSS; no Next.js runtime.
- Salesforce OAuth Web Server flow with PKCE and per-user Salesforce REST access; tokens encrypted at rest.
- Salesforce Account-first discovery with custom mappings for Industry, optional Industry Group, Team and Campaign Type, Country, State, Time Zone and HQ Region; multi-value filters, dynamic picklist suggestions, account sorting, visible contact counts and Salesforce continuation cursors.
- Contact search, account-first selection, top-10 non-engaged preselection, manual selection, and contact add/remove on existing campaigns.
- Existing campaigns reuse the same account-first discovery workflow to append new Salesforce contacts; duplicates are skipped and saved contact delivery/activity history is preserved. Campaign audiences are limited to 50 saved contacts total by `MAX_CAMPAIGN_AUDIENCE_CONTACTS` (default 50), while email, calling and cadence processing remains limited to 50 contacts per batch.
- Shared engagement calculation using TaskSubtype and EmailMessageRelation; Campaign Manager's own Outlook send Tasks do not suppress the next cadence follow-up.
- Fail-closed email/call eligibility and 50-contact batches. Eligibility is revalidated before send and Orum export.
- Claude prompt-to-filter parsing. Claude returns validated values only; SOQL is generated server-side.
- Outlook sending through Power Automate with sender verification, merge fields, sanitized HTML, CC/BCC, attachments, daily quota, send audit, uncertain-delivery state and Salesforce Task creation/retry.
- Scheduled cadence with daily/weekly schedules, IANA timezone handling, max-run limits, pause/resume/cancel, run history, atomic database claims, worker leases, stale-run recovery and manual delivery reconciliation.
- Saved campaign detail/edit, contact changes, archive/restore, Salesforce sync and activity history.
- Reports for campaign outcomes, Outlook delivery, Reply.io events, Orum calls, provider/event breakdowns, timeline and cadence runs, with CSV export.
- Orum CSV export/webhook and Salesforce Task create/reuse.
- Reply.io API v3 identity and paginated reporting sync, nested event webhook and Salesforce Task creation on unambiguous email-to-Contact matches.
- SQLAlchemy models, Alembic migrations, SQLite local storage and PostgreSQL production support.
- Regression tests, integration-readiness tests and GitHub Actions CI.

Review [docs/MIGRATION_STATUS.md](docs/MIGRATION_STATUS.md) for what is automated and what still requires live tenant validation. The UI and APIs are feature-complete for this migration pass but still require user acceptance testing against your real Salesforce layouts, Power Automate flow, Reply workspace and Orum tenant.

## Architecture

```
Browser UI (FastAPI + Jinja2 + CSS/JavaScript)
       |
FastAPI routes / Pydantic validation
       |
Campaign, eligibility, report and lifecycle services
  - Salesforce OAuth / REST / discovery / engagement
  - Outlook / Power Automate / Salesforce Task sync
  - Reply.io API v3 / webhook / activity sync
  - Orum CSV / webhook / Salesforce Task sync
  - Claude filter parser
       |
SQLAlchemy models + Alembic migrations
       |
SQLite local | PostgreSQL production
       |
Separate APScheduler worker process
  - claims due cadence rows atomically
  - tracks run/contact state
  - recovers stale leases to PAUSED + UNKNOWN
```

## Local setup (Windows PowerShell; no Docker required)

Use Python 3.11 or newer.

1. Create the virtual environment and install dependencies:

   ```powershell
   py -3.11 -m venv .venv
   .\.venv\Scripts\Activate.ps1
   python -m pip install --upgrade pip
   pip install -r requirements.txt
   Copy-Item .env.example .env
   ```

2. Generate separate session and encryption secrets:

   ```powershell
   python -c "import secrets; print(secrets.token_urlsafe(48))"
   python -c "import secrets; print(secrets.token_urlsafe(48))"
   ```

   Set SESSION_SECRET and TOKEN_ENCRYPTION_KEY in .env. Do not commit .env.

3. Configure your Salesforce Connected App for OAuth Web Server / Authorization Code with PKCE S256. Add the exact SALESFORCE_REDIRECT_URI value from .env. Configure your Salesforce My Domain URL, API scopes, and required object/field permissions.

4. Apply the schema:

   ```powershell
   alembic upgrade head
   ```

   SQLite is created under data/ automatically. Existing pre-Alembic Campaign Manager databases are extended by the migrations rather than discarded.

5. Start the web application in Terminal 1:

   ```powershell
   uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
   ```

6. Start the cadence worker in Terminal 2:

   ```powershell
   python -m app.worker
   ```

7. Open http://127.0.0.1:8000 and sign in with Salesforce. Health check: http://127.0.0.1:8000/health.

The web application and cadence worker are separate processes. Both must use the same DATABASE_URL, encryption/session settings and integration credentials. The scheduler does not run inside every web request or depend on a browser session remaining open.

## Database and migrations

Local default:

```dotenv
DATABASE_URL=sqlite:///./data/campaign_manager.db
AUTO_MIGRATE_ENABLED=true
```

Production example:

```dotenv
DATABASE_URL=postgresql+psycopg://user:password@host:5432/campaign_manager
APP_ENV=production
SESSION_SECRET=<long-random-secret>
TOKEN_ENCRYPTION_KEY=<different-long-random-secret>
AUTO_MIGRATE_ENABLED=false
```

Run `alembic upgrade head` as a one-off deployment/release step before starting web and worker processes. Disable automatic application-startup migrations in multi-instance production deployments so two services do not race to alter the schema. Use managed PostgreSQL, backups, TLS, log redaction, alerts, connection pool sizing and a tested restore process.

The cadence worker uses atomic conditional updates and database lease expiry, so overlapping processes do not claim the same due schedule. On a stale lease, in-flight sends are marked UNKNOWN and the cadence pauses. It does not automatically re-send uncertain messages. The owner must check Outlook Sent Items and reconcile each UNKNOWN recipient.

## Salesforce fields and eligibility

Defaults in .env:
- Account: Industry, Country__c, State__c, Time_zone__c, Account_HQ_Region_c__c.
- Optional Account filters: SF_ACCOUNT_INDUSTRY_GROUP_FIELD, SF_ACCOUNT_TEAM_FIELD and SF_ACCOUNT_CAMPAIGN_TYPE_FIELD.
- Contact: Email, Phone, MobilePhone, HasOptedOutOfEmail, DoNotCall.

Confirm exact API names and field-level security in your org. Email requires a valid email address and explicitly false opt-out; calling requires MobilePhone and explicitly false DoNotCall. If status cannot be read, the contact is blocked. Recent Salesforce TaskSubtype and EmailMessageRelation activity is used for engagement. Campaign Manager's own outbound Tasks are ignored for future cadence suppression.

## Outlook via Power Automate

The signed HTTPS HTTP-trigger flow receives `action=verify` or `action=send` JSON, validates `x-campaign-manager-secret`, and uses the Office 365 Outlook connector.

Verify response:
- `success=true`
- `connected=true`
- `senderEmail`
- optional `displayName`

Send response:
- `success=true`
- `accepted=true`
- optional `messageId`

Configure POWER_AUTOMATE_FLOW_URL and POWER_AUTOMATE_SHARED_SECRET server-side. Never expose these values to browser JavaScript.

Merge fields: `{{firstName}}`, `{{lastName}}`, `{{fullName}}`, `{{email}}`, `{{accountName}}`, `{{industry}}`, `{{campaignName}}`, `{{senderName}}`.

The application counts a send as ACCEPTED only when the flow explicitly confirms provider acceptance. Timeouts and 5xx failures are marked UNKNOWN; manual and scheduled send paths require the user to reconcile these against Outlook Sent Items before retry.

## Reply.io

Configure REPLY_IO_API_KEY with Reply API v3 reporting access. GET /api/integrations/reply/status calls /v3/whoami. POST /api/integrations/reply/sync?since=...&until=... backfills report events. The application matches recipients to Salesforce Contacts and creates a Salesforce Task only when exactly one Contact matches. Unmatched and ambiguous emails remain visible for review.

Reply webhooks use a nested event payload. Configure REPLY_IO_WEBHOOK_SECRET to a high-entropy value and register:

```
https://your-public-host/webhooks/reply/<REPLY_IO_WEBHOOK_SECRET>
```

Treat the callback URL as a password: use HTTPS, redact it from reverse-proxy access logs and rotate if exposed. See [docs/REPLY_IO.md](docs/REPLY_IO.md).

## Orum

Configure ORUM_ENABLED=true and ORUM_WEBHOOK_SIGNING_KEY. Use the campaign detail page to export an Orum CSV. Preserve the SalesforceContactId, SalesforceAccountId, SalesforceCampaignId and CampaignManagerCampaignId correlation columns. The webhook verifies timestamped signatures, correlates the campaign/contact, deduplicates and creates or reuses a Salesforce Task. The public webhook requires the correct Orum entitlement and HTTPS reachability.

## Discovery filters and account prioritisation

The discovery filters support searchable multi-selection for Country, Industry Group and Individual Industry. Country selection scopes the State, Time Zone and Account HQ Region options. After the Account search, the table can be refined by account name, geography and Min/Max ranges for total, engaged and non-engaged Contacts, with sort options to prioritise the Accounts that have the most non-engaged Contacts.

Per-Account metrics run asynchronously over all Contacts in the matching Account audience. They are calculated in 500-Contact batches and the range filters unlock when the calculation completes. Job status, progress and results are persisted in the `audience_metrics_jobs` database table, so polling works across web workers and the state remains available across application restarts. A job whose worker stops updating progress for 15 minutes is marked failed and can be restarted with a new account search.

## Claude prompt parsing

Set ANTHROPIC_API_KEY and optionally ANTHROPIC_MODEL. Claude returns structured filter values only, never SOQL or SQL.

## Tests and live integration checks

Run local checks:

```powershell
python -m compileall -q app migrations tests
alembic upgrade head
pytest -q
```

Live checks are opt-in. Set RUN_LIVE_INTEGRATION_TESTS=1 and provide the test-only credentials/environment values used by `tests/integration/test_live_services.py`. These checks only verify a Salesforce REST read, the Power Automate verification action, Reply.io identity and an authenticated Orum webhook probe. They do not send email or create Salesforce Tasks.

CI skips provider checks when their credentials are not configured. A skipped live test is not evidence of a working provider integration. See [docs/INTEGRATION_TESTS.md](docs/INTEGRATION_TESTS.md) for the exact safe coverage, GitHub Secrets/Variables and supervised sandbox steps. Complete an end-to-end sandbox test for each provider before enabling live outreach.
