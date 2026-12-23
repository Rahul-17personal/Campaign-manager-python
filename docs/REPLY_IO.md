# Reply.io integration

The Python edition uses Reply REST API v3 at https://api.reply.io/v3.

## API credentials and activity backfill

Create a Reply API key in Settings → API Key. Use least-privilege scopes; historical email activity reporting requires reporting:read. Store the key in REPLY_IO_API_KEY.

- GET /api/integrations/reply/status validates credentials using GET /v3/whoami.
- POST /api/integrations/reply/sync?since=2026-12-01T00:00:00Z&until=2026-12-02T00:00:00Z calls POST /v3/reporting/emails and imports returned activity rows.

Imported events are unique by provider + external event ID. For event types that represent sending, replies, bounces, calls or meaningful LinkedIn engagement, Campaign Manager looks up the recipient email in Salesforce. It creates a completed Salesforce Task only when exactly one Contact matches. No match is marked UNMATCHED; multiple matches are marked AMBIGUOUS without creating a Task.

## Webhook setup

Reply webhook payloads use a nested structure: event.id (unique event identifier), event.type (for example email_sent/email_opened/email_replied/email_bounced), event.date, contact_fields.email and optionally sequence_fields.name.

The receiver is POST /webhooks/reply/{secret}. Configure REPLY_IO_WEBHOOK_SECRET to a randomly generated high-entropy value and register the full URL with Reply:

```
https://your-public-host/webhooks/reply/<REPLY_IO_WEBHOOK_SECRET>
```

Reply's published webhook schema documents the event envelope but does not document a signed HMAC request header. The app therefore uses a secret URL path rather than relying on an undocumented signature header. Treat the complete callback URL as a password: use HTTPS, restrict access, redact this path from reverse-proxy access logs, and rotate the secret if exposed.

Start with email_sent, email_replied and email_bounced event types. email_opened may be high-volume and is stored without a Salesforce Task by default. Use the reporting sync route for periodic backfill.

The receiver associates the event with the latest local campaign containing that recipient email; if no campaign matches, it falls back to the first connected Campaign Manager user. Confirm that behavior against your Reply team ownership model before enabling team-wide subscriptions.

## References

- https://docs.reply.io/api-reference/introduction
- https://docs.reply.io/api-reference/reports/list-email-activity
- https://docs.reply.io/api-reference/webhooks
- https://support.reply.io/hc/reply-help-center/articles/webhooks-page-overview