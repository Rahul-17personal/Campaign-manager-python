# Migration status

The original repository `Rahul-17personal/campaign-manager` is a read-only source of truth. All implementation is in `Rahul-17personal/Campaign-manager-python`, on `migration/phase-1-python-application`.

## Capability inventory

| Source capability | Python branch status |
|---|---|
| Python-rendered UI (Next.js removed) | Initial workspace and reports pages; not yet full visual parity |
| Salesforce OAuth authorization code + PKCE | Implemented; credentials and connected-app callback still require tenant setup |
| Per-user Salesforce REST client and encrypted tokens | Implemented; requires Salesforce tenant verification |
| Account-first discovery | Implemented initial account search, multi-value filters, paging and filter option endpoint |
| Optional Team/Campaign Type mapping | Implemented when matching fields are configured in .env |
| Contact discovery and cursor pagination | Implemented initial; page cursor is scoped to authenticated Salesforce host |
| Contact engagement | Shared service uses TaskSubtype and EmailMessageRelation, matching the source algorithm |
| Channel-specific eligibility | Implemented fail-closed: email address/opt-out and MobilePhone/DoNotCall |
| 50-contact batch limit | Implemented in API and UI |
| Top 10 non-engaged preselection | Implemented in Python UI |
| Campaign create/list | Implemented initial |
| Claude natural-language filter parser | Implemented API and UI; parser returns filter data only, never SOQL |
| Outlook via Power Automate | Implemented initial verify/send, CC/BCC, attachment payload, merge fields and HTML sanitization |
| Outlook send audit and daily cap | Implemented initial; concurrent cross-worker reservation and crash recovery need hardening |
| Outlook -> Salesforce activity | Implemented Task creation/reuse and retry endpoint for failed activity sync |
| Salesforce Campaign/CampaignMember sync | Implemented initial; verify required fields and duplicate semantics in the target org |
| Orum CSV export | Implemented with fresh calling eligibility revalidation and correlation IDs |
| Orum webhook | Implemented signature verification, correlation checks, idempotent event processing and Salesforce Task create/reuse |
| Reply.io API v3 connection check | Implemented; requires a Reply API key with the necessary scopes |
| Reply.io reporting backfill | Implemented initial pagination and per-event normalization |
| Reply.io webhooks | Implemented nested event parsing behind a high-entropy secret URL path |
| Reply.io -> Salesforce activity | Implemented Contact email matching and Task creation when exactly one Contact matches; unmatched/ambiguous events are preserved without unsafe writes |
| Cadence scheduling | Not yet ported; durable schedule model and worker are still required |
| Saved campaign edit/resume parity | Not yet complete |
| Report parity / activity analytics | Initial campaign and send summary only |
| Full UI parity | Not yet complete |
| Alembic migrations / production deployment | Not yet complete; SQLAlchemy create_all is used for the local first run |

## Important operational conditions

- The integration secrets are not in Git. Populate only your local .env.
- Confirm Salesforce API names and object/field-level security. Missing email-opt-out or Do Not Call visibility must block execution.
- The Power Automate flow must return `success=true` and, for verify, `connected=true` plus `senderEmail`.
- Configure Reply.io API v3 credentials with the required reporting access. The webhook endpoint uses a secret URL path because the published Reply webhook envelope is documented but an HMAC signature header is not assumed. Redact the secret path from access logs.
- Orum webhook availability depends on the Orum webhook entitlement and a publicly reachable HTTPS endpoint.
- The Reply callback currently associates an event with the most recent local campaign matching that email address; if there is no match, it falls back to the first connected user. Validate this against the team's Reply account and Salesforce ownership model before team-wide use.

## Remaining migration slices

1. Port the source cadence scheduler with durable jobs, timezone rules, campaign locking, pause/resume and uncertain-send recovery.
2. Complete saved campaign editing/resuming, campaign-level activity details and report parity.
3. Add Alembic migrations, shared sessions, background worker and production-grade cross-process locking.
4. Expand regression tests for OAuth, Salesforce pagination, filters, email delivery recovery, CRM Task sync, Orum retries, Reply event mapping and daily caps.
5. Run tenant-backed integration tests for Salesforce, Power Automate, Orum and Reply.io before enabling live outreach.
