# Reply.io integration

The Python edition uses the current Reply REST API v3.

## API credentials

Create a Reply API key in Settings → API Key. Use least-privilege scopes; the current email-activity import requires reporting:read. Store the key in REPLY_IO_API_KEY in the Python app .env file.

Test from a signed-in Campaign Manager session:
- GET /api/integrations/reply/status calls GET https://api.reply.io/v3/whoami.
- POST /api/integrations/reply/sync?since=2026-12-01T00:00:00Z&until=2026-12-02T00:00:00Z calls POST /v3/reporting/emails and stores returned rows idempotently.

The reporting request contains a filters object with from/to and includeOutOfSequence. Reply API scopes and account rate limits apply.

## Webhooks

The current receiver is POST /webhooks/reply. It expects the HMAC-SHA256 hex digest of the raw request body in X-Reply-Signature and compares it to REPLY_IO_WEBHOOK_SECRET. Confirm the exact signing/header support for the webhook subscription in your Reply workspace before enabling this receiver. If your workspace cannot send this header, do not expose this route publicly; use the reporting sync route or an authenticated gateway.

At this migration stage, imported events are stored in ActivityEvent with provider, external ID, raw payload, event type and sync status. The next slice will resolve Reply email to a Salesforce Contact, create a Salesforce Task, and mark the event synced; uniqueness on provider + external ID prevents repeated ingestion.

Official references:
- https://docs.reply.io/api-reference/introduction
- https://docs.reply.io/api-reference/reports/list-email-activity
- https://support.reply.io/hc/reply-help-center/articles/webhooks-page-overview
