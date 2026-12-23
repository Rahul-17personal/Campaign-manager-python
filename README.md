# Campaign Manager — Python Edition

This repository is the **only migration target**. The original Next.js repository `Rahul-17personal/campaign-manager` is a read-only behavioral reference and must not be modified.

## Current migration slice

This is an active migration branch, not a claim that all source features have reached production parity.

Implemented in this branch:

- Python-rendered application UI using FastAPI + Jinja2 and static CSS/JavaScript (no Next.js runtime).
- Salesforce OAuth Web Server flow with PKCE; each user works with their own Salesforce identity and REST permissions.
- Encrypted Salesforce access/refresh token storage.
- Salesforce Account-first discovery with custom field mappings for Industry, Team, Campaign Type, Country, State, Time Zone and HQ Region; multi-value filters and continuation cursors.
- Contact discovery, relationship-aware engagement calculation using TaskSubtype and EmailMessageRelation, and account context for email personalization.
- Fail-closed channel eligibility: email requires a valid email and explicitly false HasOptedOutOfEmail; calling requires MobilePhone and explicitly false DoNotCall. Recent email/call/task engagement is checked again before execution.
- Maximum 50 contacts per personalized campaign batch and top-10 non-engaged preselection in the UI.
- Claude natural-language campaign filter parsing; Claude returns a validated filter object and never generates SOQL.
- Outlook sending through Power Automate, including sender verification, merge fields, safe HTML cleanup, CC/BCC, attachments, send audit, daily cap and delivery-uncertain state.
- Salesforce Task logging/retry for Outlook messages accepted by Power Automate.
- Salesforce Campaign/CampaignMember sync.
- Orum CSV export with fresh eligibility validation, signed webhook intake and Salesforce Task create/reuse.
- Reply.io API v3 connection check, paginated email activity backfill, webhook event ingestion, duplicate protection and Salesforce Task creation when a single Contact matches.
- SQLite local database by default; PostgreSQL by setting DATABASE_URL.
- Initial regression tests and a GitHub Actions Python CI workflow.

See [docs/MIGRATION_STATUS.md](docs/MIGRATION_STATUS.md) for the explicit source parity inventory and remaining work.

## Architecture

```
Python UI (FastAPI + Jinja2 + CSS/JavaScript)
      |
FastAPI routes and Pydantic request validation
      |
Services
  - Salesforce OAuth / REST / discovery / engagement
  - Campaign and eligibility engine
  - Outlook / Power Automate sender
  - Reply.io API v3 / activity sync
  - Orum CSV / webhook / CRM Task bridge
  - Claude campaign prompt parser
      |
SQLAlchemy models and persistence
      |
SQLite (local) | PostgreSQL (production)
```

## Local setup on Windows PowerShell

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

3. Configure Salesforce OAuth Web Server / Authorization Code flow with PKCE S256. Set SALESFORCE_CLIENT_ID and the exact SALESFORCE_REDIRECT_URI from .env. Use your Salesforce My Domain URL, login.salesforce.com or test.salesforce.com as applicable.

4. Start the app:

   ```powershell
   uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
   ```

5. Open http://127.0.0.1:8000. Health check: http://127.0.0.1:8000/health.

No Docker or PostgreSQL service is required for local development. SQLite creates its database under data/.

## Production database

Set DATABASE_URL to a PostgreSQL URL, for example:

```dotenv
DATABASE_URL=postgresql+psycopg://user:password@host:5432/campaign_manager
APP_ENV=production
SESSION_SECRET=<long-random-secret>
TOKEN_ENCRYPTION_KEY=<different-long-random-secret>
```

Before production, add Alembic migrations, a shared session/state strategy, durable background workers, distributed locks, rate limiting, HTTPS, secret redaction, backups and multi-worker tests. The current schema is initialized with SQLAlchemy create_all for local bring-up; it is not a production migration strategy.

## Salesforce fields

Defaults in .env:
- Account: Industry, Country__c, State__c, Time_zone__c, Account_HQ_Region_c__c
- Optional Account filters: SF_ACCOUNT_TEAM_FIELD and SF_ACCOUNT_CAMPAIGN_TYPE_FIELD
- Contact: Email, Phone, MobilePhone, HasOptedOutOfEmail, DoNotCall

Confirm the API names and field-level access in your org. Missing opt-out or Do Not Call visibility must block execution rather than assume eligibility.

## Outlook through Power Automate

The configured HTTP-trigger flow receives `action=verify` or `action=send` JSON. It must validate the `x-campaign-manager-secret` header and use the Office 365 Outlook connection. Verification returns `success=true`, `connected=true`, `senderEmail` and optionally `displayName`. Sending returns `success=true` and `accepted=true`.

Configure POWER_AUTOMATE_FLOW_URL with the complete signed HTTPS trigger URL and POWER_AUTOMATE_SHARED_SECRET with a separate random secret. Keep both out of source control.

Merge fields: `{{firstName}}`, `{{lastName}}`, `{{fullName}}`, `{{email}}`, `{{accountName}}`, `{{industry}}`, `{{campaignName}}`, `{{senderName}}`.

## Reply.io activity synchronization

The adapter uses Reply API v3 at https://api.reply.io with Bearer API-key authentication. Configure REPLY_IO_API_KEY with reporting access. GET /api/integrations/reply/status validates credentials. POST /api/integrations/reply/sync?since=...&until=... backfills individual email events. The app stores event IDs idempotently and creates completed Salesforce Tasks when exactly one Contact matches the recipient email; unmatched or ambiguous contacts are stored for review without an unsafe CRM write.

Reply webhook payloads are parsed from the nested event envelope. Configure REPLY_IO_WEBHOOK_SECRET to a high-entropy value and register the full callback path:

```
https://your-public-host/webhooks/reply/<REPLY_IO_WEBHOOK_SECRET>
```

Treat that URL as a password. Use HTTPS, redact the callback path from reverse-proxy access logs and rotate the secret if exposed. The app does not assume an undocumented Reply HMAC header. See [docs/REPLY_IO.md](docs/REPLY_IO.md).

## Orum calling integration

Configure ORUM_ENABLED=true and ORUM_WEBHOOK_SIGNING_KEY. Import the Orum CSV from the calling campaign; retain SalesforceContactId and CampaignManagerCampaignId columns. The webhook verifies the Orum signature, checks campaign/contact membership and phone correlation, and creates or reuses a completed Salesforce Task for the call disposition. Orum webhook delivery requires a publicly reachable HTTPS endpoint and the necessary Orum subscription entitlement.

## Claude prompt parsing

Set ANTHROPIC_API_KEY and optionally ANTHROPIC_MODEL. The prompt parser returns only validated campaign filter values; all SOQL generation remains server-side.

## Run checks

```powershell
python -m compileall -q app
pytest -q
```

The connected-service workflows still require tenant credentials and end-to-end verification. Do not enable live outreach until those checks pass.
