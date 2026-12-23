# Architecture

## Runtime

- FastAPI serves the Python-rendered Jinja2 UI, JSON API and external webhooks.
- Starlette signed sessions hold the authenticated app user ID and short-lived OAuth state.
- Salesforce OAuth uses PKCE. Access/refresh tokens are encrypted in SQLAlchemy persistence.
- Every CRM query is made using the currently authenticated user's Salesforce token.
- Pydantic validates all API request bodies.
- SQLAlchemy abstracts SQLite local storage and PostgreSQL deployment storage.
- Provider integrations live in dedicated modules, not in the templates.

## Main data flow

```mermaid
flowchart TB
  Browser[Python-rendered UI]
  API[FastAPI routes]
  Services[Campaign and eligibility services]
  SF[Salesforce REST API]
  PA[Power Automate]
  Outlook[Office 365 Outlook]
  Reply[Reply.io API v3 and webhook]
  Orum[Orum CSV and webhook]
  Claude[Claude API]
  DB[(SQLite local / PostgreSQL production)]

  Browser --> API
  API --> Services
  Services --> SF
  Services --> DB
  API --> PA --> Outlook
  Outlook -. send activity .-> Services
  Reply <--> API
  Orum <--> API
  API <--> Claude
```

## Key tables

| Table | Purpose |
|---|---|
| users | Salesforce identity, org, instance URL and encrypted tokens |
| campaigns | Campaign owner, channel, filters, status and Salesforce Campaign ID |
| campaign_contacts | Contact selection, contact details and email/call status |
| activity_events | Provider events from Outlook, Reply.io and Orum; unique provider/event ID supports idempotency |
| email_send_logs | Per-contact send reservation, delivery state, daily cap and failure audit |

## Security boundaries

1. Salesforce field API names are validated before being interpolated into SOQL. Values are escaped and passed to the Salesforce query endpoint.
2. The logged-in Salesforce user determines the bearer token and therefore the records/fields available to the app.
3. Email and call eligibility fails closed when opt-out or Do Not Call status cannot be verified.
4. Outreach is revalidated immediately before email send or Orum export.
5. Outlook, Reply.io and Orum secrets remain server-side and must never be embedded in static JavaScript.
6. Provider callbacks use event correlation IDs and idempotency keys. The Reply.io callback URL contains a high-entropy secret and must be redacted from proxy logs.
7. The UI is not a security boundary: API routes independently check session ownership and campaign membership.

## Local and production storage

Local development uses SQLite and does not require Docker. PostgreSQL is selected by DATABASE_URL for production. Before multi-worker production use, add Alembic migrations, shared sessions, background workers, distributed locks, backup/restore, monitoring and rate limits.
