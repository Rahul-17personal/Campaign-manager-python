# Campaign Manager — Python Edition

This repository is the **only migration target**. The original Next.js repository is a read-only behavioral reference and must not be modified.

## What is in this first migration slice

- Python-rendered web pages using FastAPI + Jinja2 (no Next.js runtime).
- FastAPI APIs for Salesforce account/contact discovery, campaigns, Outlook send, Salesforce campaign sync and reporting.
- Salesforce OAuth authorization-code flow with PKCE and per-user identity.
- Encrypted Salesforce access/refresh token persistence.
- SQLAlchemy data models; SQLite by default for local development, PostgreSQL by setting DATABASE_URL.
- Permission-aware Salesforce REST client and safe field-name/SOQL helpers.
- Channel-specific eligibility checks: valid email + explicitly false opt-out for email; mobile + explicitly false Do Not Call for calling; recent Salesforce activity is excluded.
- Hard 50-contact campaign batch limit.
- Power Automate / Outlook send adapter.
- Orum CSV export shape and signed webhook intake.
- Reply.io API v3 whoami check and email-activity reporting import with event de-duplication.
- Initial smoke tests.

This is **Phase 1**, not a claim that every source workflow has reached production parity. The precise gap list is in docs/MIGRATION_STATUS.md.

## Architecture

```
Python web UI (FastAPI + Jinja2 + static JS/CSS)
    |
    +-- REST endpoints
    +-- Salesforce OAuth PKCE and per-user REST client
    +-- Campaign/eligibility/reporting services
    +-- Power Automate -> Outlook
    +-- Reply.io API v3 + webhook receiver
    +-- Orum CSV + webhook receiver
    |
SQLAlchemy models / repository persistence
    |
SQLite local development | PostgreSQL production
```

## Run locally on Windows PowerShell

1. Use Python 3.11 or newer:

   ```powershell
   py -3.11 -m venv .venv
   .\.venv\Scripts\Activate.ps1
   python -m pip install --upgrade pip
   pip install -r requirements.txt
   Copy-Item .env.example .env
   ```

2. Generate two separate secrets:

   ```powershell
   python -c "import secrets; print(secrets.token_urlsafe(48))"
   python -c "import secrets; print(secrets.token_urlsafe(48))"
   ```

   Put one in SESSION_SECRET and another in TOKEN_ENCRYPTION_KEY. Never commit .env.

3. Configure Salesforce OAuth Web Server / Authorization Code flow with PKCE S256. Set SALESFORCE_CLIENT_ID and the exact SALESFORCE_REDIRECT_URI from .env. Use your Salesforce My Domain login URL or login.salesforce.com / test.salesforce.com as appropriate.

4. Start the app:

   ```powershell
   uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
   ```

5. Open http://127.0.0.1:8000 and choose Continue with Salesforce. Health endpoint: http://127.0.0.1:8000/health.

No Docker or PostgreSQL service is required for local development. SQLite creates its data file under data/.

## Production database

Set DATABASE_URL to a PostgreSQL URL, for example:

```dotenv
DATABASE_URL=postgresql+psycopg://user:password@host:5432/campaign_manager
APP_ENV=production
SESSION_SECRET=<random-secret>
TOKEN_ENCRYPTION_KEY=<different-random-secret>
```

Before production, add Alembic migrations, a durable shared session/state strategy, a background worker, distributed job locks, rate limiting, HTTPS, log redaction, backup/restore, and multi-worker testing. Do not run multiple app workers against a SQLite development file.

## Existing Salesforce field mappings

Default fields are configurable in .env. Account filters: Industry, Country__c, State__c, Time_zone__c, Account_HQ_Region_c__c. Contact fields: Email, Phone, MobilePhone, HasOptedOutOfEmail, DoNotCall.

Every discovery API request uses the signed-in Salesforce user's access token. Confirm your org's custom field API names and object/field-level security before enabling campaign operations.

## Outlook / Power Automate

The configured HTTP-trigger flow receives JSON containing action=send, to, subject, html, cc and bcc. It must validate x-campaign-manager-secret, use the Office 365 Outlook connector, and respond with success=true and accepted=true. The flow URL and shared secret stay server-side. Configure POWER_AUTOMATE_FLOW_URL and POWER_AUTOMATE_SHARED_SECRET.

## Reply.io

Reply API v3 uses base URL https://api.reply.io, v3 endpoints, and Bearer token authentication. The current app checks credentials via GET /v3/whoami and imports individual email activity via POST /v3/reporting/emails; configure REPLY_IO_API_KEY with reporting:read scope. The activity import is a backfill/sync path and stores each record idempotently.

Reply webhooks use the nested event envelope (event.id, event.type, event.date, contact_fields.email). Protect the callback with a high-entropy secret URL path: configure the Reply webhook destination as https://your-public-host/webhooks/reply/<REPLY_IO_WEBHOOK_SECRET>. Treat the URL as a credential, redact it from access logs, and rotate it if exposed. The receiver stores each event idempotently and attempts to create a Salesforce Task when one unique Contact matches the recipient email. See docs/REPLY_IO.md.

## Orum

Orum webhook intake requires ORUM_ENABLED=true, ORUM_WEBHOOK_SIGNING_KEY, x-webhook-signature, and the correlation IDs CampaignManagerCampaignId and SalesforceContactId. The Python edition exposes an Orum CSV export endpoint. Salesforce Task creation for Orum events is still on the migration backlog.

## Run tests

```powershell
pytest
```
