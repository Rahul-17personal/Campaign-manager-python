# Migration status

All work in this pass is in `Rahul-17personal/Campaign-manager-python`, branch `migration/phase-1-python-application`. The original `Rahul-17personal/campaign-manager` Next.js repository remains read-only and unchanged.

## Requested completion checklist

| Requested step | Python implementation | Verification state |
|---|---|---|
| 1. Scheduled cadence, pause/resume and execution recovery | Daily/weekly timezone-aware scheduling; max-run limits; separate worker; database run records and leases; atomic claims; stale-run recovery; pause/resume/cancel; UNKNOWN delivery handling; Outlook reconciliation | CI passed on the final lifecycle-guard commit: 28 passed, 4 skipped |
| 2. Saved campaign editing and lifecycle | Detail/read API; edit name/filter/lookback/contact set; add/remove eligible contacts; archive/restore; Salesforce sync; activity/run history | Implemented; tenant ownership/permission UAT still needed |
| 3. Reporting and activity analytics | Date ranges; campaign/account/contact counts; Outlook accepted/failed/unknown; Reply opens/clicks/replies/bounces/opt-outs; Orum calls; cadence run counts; provider/event breakdown; timeline; CSV export | Implemented from local persisted events; accuracy depends on provider activity sync being configured |
| 4. Frontend parity | Account-first filters incl. Industry Group; sorting/counts; prompt parsing; contacts/engagement; selection; campaign details; contact add/remove; email send; Orum export; cadence UI; reconciliation; reports; integrations | Core campaign workflows are present; pixel-perfect parity, accessibility and real-user acceptance testing remain |
| 5. Alembic and background processing | Alembic revisions 0001–0003; versioned schema startup option; standalone APScheduler worker; PostgreSQL-ready durable state; atomic claim/quota updates; lease recovery | Clean SQLite and PostgreSQL 16 migrations passed in CI; PostgreSQL deployment and sustained multi-process load testing still required |
| 6. Regression and live provider checks | Unit/regression suite; migration stage in CI; opt-in live tests for safe Salesforce read, Outlook flow verification, Reply identity and authenticated Orum webhook probe | Regression CI passed (28 passed, 4 skipped); live provider probes skipped until credentials and endpoint are configured; side-effecting sandbox UAT remains outstanding |

## Important runtime behavior

- Start the web service and worker as separate processes. The worker command is `python -m app.worker`.
- A cadence execution revalidates email eligibility before each run.
- Daily sends are atomically reserved per user and local timezone.
- A timeout, 5xx response, or worker crash while a contact is in `SENDING` is treated as `UNKNOWN`, not automatically retried.
- A stale worker lease pauses the cadence and marks in-flight send attempts `UNKNOWN`.
- The user must inspect Outlook Sent Items and explicitly reconcile an uncertain contact as ACCEPTED or NOT_SENT before the cadence can resume.
- Campaign Manager's own marked Outlook Tasks are excluded from external engagement suppression, allowing a scheduled follow-up to continue.
- Campaign edits cannot remove contacts with accepted/uncertain email sends or completed call activity.
- Campaign deletion is a soft archive in this Python pass. It preserves audit history and does not delete the remote Salesforce Campaign record.

## Discovery filter alignment

The Python discovery page now uses searchable checkbox multi-selects for Country, Industry Groups and Individual Industries. Country selection refreshes the dependent State, Time Zone and Account HQ Region choices. The Account table includes account search, those dependent filters, Min/Max ranges for total/engaged/non-engaged contacts, engagement-based sorting, 100-row keyset pagination and retained Account selections while the local table filters change.

Per-Account engagement metrics are calculated asynchronously across the entire matching Contact audience in 500-contact batches. Job status, progress and results are stored in the `audience_metrics_jobs` database table so polling works across web workers. A job with no progress heartbeat for 15 minutes is marked failed and can be restarted with a fresh account search. The range controls remain disabled until the calculation is complete.

## External integration gates

The latest verified CI run for the filter/workspace changes reported 33 passed and 4 skipped. The skipped tests are the provider connection probes because live secrets/endpoints were not configured; no real email was sent and no provider-side CRM activity or call was created.

No integration credentials or live tenant were supplied in this execution. The live tests are therefore opt-in and may report skipped. A passing local test suite or a skipped provider test does not prove that your real environment is connected.

Before live outreach, perform supervised sandbox checks for:
1. Salesforce OAuth, field-level access, Task/CampaignMember write permissions and token refresh.
2. Power Automate verify/send response shape, sender identity, attachments, and Outlook Sent Items.
3. Reply API key scopes, report pagination, webhook URL setup, recipient-to-Contact resolution and Salesforce Task write.
4. Orum webhook entitlement, public HTTPS delivery, signature format, correlation columns, call disposition mapping and Salesforce Task write.

## Remaining production-readiness work

- Run sustained concurrent worker/send load tests against PostgreSQL.
- Set up production secrets, HTTPS, reverse-proxy redaction for the Reply callback path, backups, monitoring, log retention and alerting.
- Complete sandbox UAT using your Salesforce and provider tenants before switching from test campaigns to real recipients.
