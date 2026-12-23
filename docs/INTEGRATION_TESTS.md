# Integration test runbook

## Automated regression suite

The pull/push workflow runs:
- Python compile checks.
- Browser JavaScript syntax checks.
- Alembic upgrade on clean SQLite.
- Alembic upgrade on PostgreSQL 16.
- PostgreSQL concurrent daily quota reservation test.
- Cadence timezone, pause/recovery and quota tests.
- HTML sanitization, merge fields, Orum signature/parser and reporting tests.
- FastAPI health, rendered-page and static-asset smoke tests.

Run locally:

```powershell
python -m compileall -q app migrations tests
node --check app/static/app.js
node --check app/static/campaign.js
alembic upgrade head
pytest -q
```

## Live provider connection checks

The repository includes opt-in live checks in `tests/integration/test_live_services.py`. They are intentionally safe and do not send real emails or create Salesforce Tasks:

| Provider | Live action | What it confirms | What it does not confirm |
|---|---|---|---|
| Salesforce | GET REST API limits | Bearer token and instance URL are valid for a read | OAuth interactive login, Task/Campaign write, field-level permissions for your actual campaign objects |
| Power Automate / Outlook | Invoke flow action=verify | Flow URL, shared secret and connected sender identity | Actual email send/delivery, attachments, merge fields or Sent Items |
| Reply.io | GET /v3/whoami | API key is accepted | Report scope, activity pagination, webhook delivery and Salesforce Task write |
| Orum | Signed health probe to webhook URL | Public HTTPS endpoint, configured signing secret and receiver response | Orum platform delivery, actual call disposition schema or CRM Task write |

A green result from this suite means the listed safe probe passed; it is not a substitute for live end-to-end UAT.

## Configure GitHub Actions

In the new repository, open **Settings → Secrets and variables → Actions**.

Add this repository variable:

- `RUN_LIVE_INTEGRATION_TESTS` = `1`

Add these Actions secrets:
- `LIVE_SF_ACCESS_TOKEN`
- `LIVE_SF_INSTANCE_URL`
- `POWER_AUTOMATE_FLOW_URL`
- `POWER_AUTOMATE_SHARED_SECRET`
- `REPLY_IO_API_KEY`
- `LIVE_ORUM_WEBHOOK_URL`
- `ORUM_WEBHOOK_SIGNING_KEY`

Use a non-production Salesforce sandbox and test provider tenants. The token is read-only for the Salesforce limits probe. The Orum probe sends a signed event with event type `campaign-manager-health-check`; the receiver should acknowledge and ignore it without creating a Task.

After saving the values, use **Actions → Python CI → Run workflow** on `migration/phase-1-python-application`.

## Remaining supervised end-to-end checks

Before using real recipients, complete controlled tests with a designated test Contact and mailbox:
1. Salesforce OAuth browser login, token refresh, object/field read, Task create and Campaign/CampaignMember write.
2. Power Automate verify, one explicit test send to a designated mailbox, attachment delivery, merge-field rendering and Sent Items verification.
3. Reply.io reporting read, webhook delivery with a real Reply event, unique Contact resolution and Salesforce Task write.
4. Orum CSV import, actual Orum test call/disposition delivery, signature verification, deduplication and Salesforce Task creation.

These side-effect tests are not run automatically because a CI workflow should never send email, create CRM activity or place calls without an explicitly configured sandbox Contact, designated test mailbox and provider-specific authorization. No live tenant credentials were supplied for this migration session.
