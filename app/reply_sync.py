from datetime import datetime, timezone
from sqlalchemy.orm import Session
from app.models import ActivityEvent, User
from app.config import settings
from app.salesforce import SalesforceClient, soql_literal, valid_field

TASK_EVENT_TYPES = {
    "email_sent", "email_replied", "email_bounced", "email_auto_reply",
    "contact_opted_out", "contact_called", "linkedin_message_sent",
    "linkedin_message_replied", "linkedin_connection_request_sent",
    "linkedin_connection_request_accepted", "contact_replied",
}

def parse_event_datetime(value: str | None) -> datetime:
    if not value:
        return datetime.now(timezone.utc)
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return datetime.now(timezone.utc)

def stable_event_hash(payload: dict) -> str:
    import hashlib
    import json
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode("utf-8")).hexdigest()

async def ingest_reply_activity(
    db: Session,
    user: User,
    external_id: str,
    event_type: str,
    event_at: str | None,
    contact_email: str | None,
    payload: dict,
) -> dict:
    existing = db.query(ActivityEvent).filter_by(provider="REPLY_IO", external_id=external_id).one_or_none()
    if existing:
        return {"duplicate": True, "status": existing.sync_status, "salesforce_task_id": existing.salesforce_task_id}

    row = ActivityEvent(
        user_id=user.id,
        provider="REPLY_IO",
        external_id=external_id,
        contact_email=contact_email,
        event_type=event_type,
        event_at=parse_event_datetime(event_at),
        payload=payload,
        sync_status="PENDING",
    )
    db.add(row)
    db.commit()
    db.refresh(row)

    if event_type not in TASK_EVENT_TYPES:
        row.sync_status = "STORED"
        db.commit()
        return {"duplicate": False, "status": row.sync_status, "salesforce_task_id": None}

    if not contact_email:
        row.sync_status = "UNMATCHED"
        row.payload = {**payload, "_sync_error": "Reply event did not include contact_fields.email."}
        db.commit()
        return {"duplicate": False, "status": row.sync_status, "salesforce_task_id": None}

    sf = SalesforceClient(user, db)
    try:
        matches = await sf.query_all(
            "SELECT Id, Name FROM Contact WHERE " + valid_field(settings.sf_contact_email_field) + " = " + soql_literal(contact_email.strip()) + " LIMIT 2",
            2,
        )
        if not matches:
            row.sync_status = "UNMATCHED"
            row.payload = {**payload, "_sync_error": "No Salesforce Contact matched the Reply email address."}
            db.commit()
            return {"duplicate": False, "status": row.sync_status, "salesforce_task_id": None}
        if len(matches) > 1:
            row.sync_status = "AMBIGUOUS"
            row.payload = {**payload, "_sync_error": "Multiple Salesforce Contacts share this email; no Task was created."}
            db.commit()
            return {"duplicate": False, "status": row.sync_status, "salesforce_task_id": None}

        contact = matches[0]
        event_label = event_type.replace("_", " ").title()
        sequence = payload.get("sequence_fields") if isinstance(payload.get("sequence_fields"), dict) else {}
        sequence_name = sequence.get("name") if isinstance(sequence, dict) else None
        subject = ("[Reply.io] " + event_label)[:255]
        description_parts = [
            "Source: Reply.io",
            "Event: " + event_type,
            "Contact email: " + contact_email,
            "Event time: " + row.event_at.isoformat(),
        ]
        if sequence_name:
            description_parts.append("Sequence: " + str(sequence_name))
        if isinstance(payload.get("reply_inbox_category_name"), str):
            description_parts.append("Reply category: " + payload["reply_inbox_category_name"])
        message_url = payload.get("reply_message_url") or payload.get("sent_message_url")
        if isinstance(message_url, str):
            description_parts.append("Message reference: " + message_url[:1500])
        task = await sf.create("Task", {
            "Subject": subject,
            "Status": "Completed",
            "Priority": "Normal",
            "WhoId": contact["Id"],
            "ActivityDate": row.event_at.date().isoformat(),
            "Description": "\n".join(description_parts)[:30000],
        })
        row.salesforce_contact_id = contact["Id"]
        row.salesforce_task_id = task.get("id")
        row.sync_status = "SYNCED" if task.get("id") else "FAILED"
        if not task.get("id"):
            row.payload = {**payload, "_sync_error": "Salesforce did not return a Task ID."}
    except Exception as exc:
        row.sync_status = "FAILED"
        row.payload = {**payload, "_sync_error": str(exc)[:1000]}
    db.commit()
    return {"duplicate": False, "status": row.sync_status, "salesforce_task_id": row.salesforce_task_id}
