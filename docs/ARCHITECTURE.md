# Architecture

## Runtime

- FastAPI serves the Python-rendered Jinja2 UI, JSON APIs and external webhooks.
- Starlette signed sessions hold the authenticated app user ID and short-lived OAuth state.
- Salesforce OAuth uses PKCE. Access and refresh tokens are encrypted in SQLAlchemy persistence.
- Every Salesforce API request uses the currently authenticated user's bearer token and Salesforce permissions.
- Pydantic validates API request bodies; campaign ownership is checked server-side on every campaign endpoint.
- SQLAlchemy models persist campaign state, contact outcomes, send attempts, cadence schedules, run history, audit events and provider activity.
- Alembic owns schema versioning. Web and worker services share the same database.
- The APScheduler worker runs as a dedicated process (not inside FastAPI request workers).

## Main data flow

```mermaid
flowchart TB
  Browser[Python-rendered UI]
  API[FastAPI routes]
  Services[Campaign / eligibility / reporting]
  SF[Salesforce REST API]
  PA[Power Automate]
  Outlook[Office 365 Outlook]
  Reply[Reply.io API v3 and webhook]
  Orum[Orum CSV and webhook]
  Claude[Claude API]
  DB[(SQLite local / PostgreSQL production)]
  Worker[Separate APScheduler worker]

  Browser --> API
  API --> Services
  Services <--> SF
  Services <--> DB
  API --> PA --> Outlook
  Reply <--> API
  Orum <--> API
  API <--> Claude
  Worker <--> DB
  Worker --> PA
  Worker --> SF
```

## Campaign cadence state machine

```mermaid
stateDiagram-v2
  [*] --> ACTIVE
  ACTIVE --> RUNNING: database claim
  RUNNING --> ACTIVE: run complete / next run calculated
  RUNNING --> COMPLETED: max runs reached
  RUNNING --> PAUSED: uncertain delivery / stale lease
  ACTIVE --> PAUSED: owner pauses
  PAUSED --> ACTIVE: owner resumes after reconciliation
  FAILED --> ACTIVE: owner resumes after reconciliation
  PAUSED --> CANCELLED: owner cancels
  ACTIVE --> CANCELLED: owner cancels
```

An atomic conditional database update claims each due cadence and assigns a lease. A run records its run number, counts and timestamps. Every recipient has a send state and an idempotent attempt key. If a lease expires while a send may have been in flight, the worker records UNKNOWN, pauses the cadence and does not automatically resend. The campaign owner must check Outlook Sent Items and reconcile the result before resuming.

## Key tables

| Table | Purpose |
|---|---|
| users | Salesforce identity, org, instance URL and encrypted OAuth tokens |
| campaigns | Campaign owner, channel, filters, status, local/remote IDs and archive state |
| campaign_contacts | Contact selection, Salesforce IDs, account context and email/call send states |
| campaign_cadences | Schedule frequency, timezone, run state, next run and worker lease |
| campaign_runs | Durable cadence/manual run history and outcome counters |
| campaign_audit | Campaign and cadence lifecycle events |
| email_send_logs | Idempotent send-attempt key, daily quota date, delivery result and failure reason |
| user_daily_send_quotas | Atomic per-user send cap reservations |
| activity_events | Outlook, Reply.io and Orum provider activity; unique provider/event ID supports idempotency |

## Security boundaries

1. Salesforce object and field API names are validated before SOQL interpolation. Filter values are escaped.
2. The authenticated Salesforce identity determines the access token and which records/fields are visible.
3. Email/call eligibility fails closed when opt-out or Do Not Call status cannot be verified.
4. Outreach is revalidated before send and Orum export.
5. Outlook, Reply.io, Orum and Claude secrets stay server-side; they are never embedded in static JavaScript.
6. Provider callbacks use correlation IDs and idempotency keys. The Reply callback URL contains a high-entropy secret and must be redacted from proxy logs.
7. The UI is not a security boundary: API routes independently check session ownership, campaign ownership and contact membership.
8. UNKNOWN delivery is never automatically retried. Manual reconciliation is required.

## Account discovery and audience metrics

The discovery workspace uses searchable multi-select filters for Country, Industry Group and Individual Industry. Industry Groups expand into their mapped Salesforce Industry values before the Account query is built. The selected Countries also scope the dependent State, Time Zone and Account HQ Region option lists.

Account results are paged in 100-row keyset batches ordered by Account Name and ID. The engagement calculation is started once for the complete matching Account audience, not one page at a time. It scans matching Contacts in batches of 500, aggregates recent Task activity by Contact and includes EmailMessageRelation records. Per-Account totals, engaged and non-engaged counts are returned when the job completes; the UI unlocks the corresponding Min/Max fields only after the metrics are complete.

**Audience metrics job state:** job ownership, status, progress, summary and errors are stored in the shared `audience_metrics_jobs` SQL table. Poll requests can therefore be served by another Uvicorn worker and do not depend on the in-memory dictionary of the worker that started the task. The async calculation itself runs in the web process that accepted the search. If that process stops, a job with no database heartbeat for 15 minutes is marked failed so the user can start a fresh search.

## Deployment topology

Run three separate components:

1. **Web service:** `uvicorn app.main:app`. Audience-metrics job state is shared through the application database, so polling is compatible with multiple web workers. Configure a shared session strategy and shared database when running multiple replicas.
2. **Cadence worker:** `python -m app.worker` as a managed long-running process. It can be restarted safely; lease recovery turns abandoned SENDING results into UNKNOWN and pauses the schedule.
3. **Database:** SQLite for local single-machine development; managed PostgreSQL for production.

Run `alembic upgrade head` once per release before scaling the services. In multi-instance production, set AUTO_MIGRATE_ENABLED=false so web and worker processes do not race the schema upgrade. Use HTTPS, backup/restore, log redaction, monitoring, retention policies, connection pool sizing and alerting. Run concurrent-worker and PostgreSQL load tests before live rollout.
