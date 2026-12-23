# Migration status

The original repository Rahul-17personal/campaign-manager is the source of truth and must remain unchanged. All implementation belongs in Rahul-17personal/Campaign-manager-python.

| Existing source capability | Python migration state |
|---|---|
| Salesforce OAuth + PKCE | Initial implementation |
| Per-user Salesforce REST client | Initial implementation |
| Account filters | Initial API implementation |
| Contact discovery | Initial API implementation |
| Contact pagination | nextRecordsUrl returned; full UI cursor controls pending |
| Channel-specific eligibility | Initial fail-closed implementation |
| 50-contact batch limit | Implemented |
| Recent Task activity exclusion | Implemented |
| EmailMessage activity exclusion | Best-effort; depends on org/profile field visibility |
| Create/list campaigns | Initial implementation |
| Outlook via Power Automate | Initial send adapter; attachments/templates/ambiguous-send recovery pending |
| Salesforce Campaign/CampaignMember sync | Initial implementation; verify org-required fields |
| Orum CSV export | Initial endpoint |
| Orum webhook | Event persisted; Salesforce Task processing pending |
| Reply.io API v3 auth | Initial implementation |
| Reply.io reporting sync | Initial implementation |
| Reply webhook | Guarded receiver; validate provider signature support before activation |
| Reply activity -> Salesforce Task | Pending |
| Claude prompt parsing | Pending |
| Cadence scheduler | Pending |
| Full report parity | Pending |
| Full discovery/contact-selection UI parity | Pending |
| Alembic migrations and production hardening | Pending |

## Next slices

1. Complete account-first two-stage selection, search cursor controls, account/contact metrics and dependent region filters.
2. Add email composer, personalization, attachments, per-user send limits, ambiguous-send recovery and Outlook activity synchronization to Salesforce.
3. Implement Orum disposition-to-Salesforce Task creation, retry/idempotency and call reporting.
4. Complete Reply contact matching, sequence association, event normalization, Salesforce Task creation and duplicate suppression.
5. Port cadence to a durable background worker with campaign-level locks.
6. Port Claude prompt parsing, richer reporting, regression tests and production hardening.
