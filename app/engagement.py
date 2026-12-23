from datetime import datetime, timedelta, timezone
from app.salesforce import SalesforceClient, soql_in

def _newest(current: str | None, candidate: str | None) -> str | None:
    if not candidate:
        return current
    if not current:
        return candidate
    try:
        return candidate if datetime.fromisoformat(candidate.replace("Z", "+00:00")) > datetime.fromisoformat(current.replace("Z", "+00:00")) else current
    except ValueError:
        return candidate or current

async def calculate_engagement(
    client: SalesforceClient,
    contact_ids: list[str],
    lookback_days: int = 90,
) -> dict[str, dict]:
    result = {
        contact_id: {
            "email_engaged": False, "last_email_at": None,
            "call_engaged": False, "last_call_at": None,
            "task_engaged": False, "last_task_at": None,
        }
        for contact_id in contact_ids
    }
    if not contact_ids:
        return result

    since = (datetime.now(timezone.utc) - timedelta(days=lookback_days)).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    ids = soql_in(contact_ids)

    # Match the source application: TaskSubtype is the supported activity type;
    # CreatedDate is the lookback filter and ActivityDate is the preferred display date.
    tasks = await client.query_all(
        "SELECT Id, WhoId, TaskSubtype, Subject, ActivityDate, CreatedDate "
        "FROM Task WHERE WhoId IN " + ids +
        " AND CreatedDate >= " + since +
        " ORDER BY CreatedDate DESC LIMIT 10000",
        10000,
    )
    relations = await client.query_all(
        "SELECT Id, EmailMessageId, RelationId FROM EmailMessageRelation "
        "WHERE RelationId IN " + ids +
        " AND EmailMessageId IN (SELECT Id FROM EmailMessage WHERE CreatedDate >= " + since + ") "
        "LIMIT 10000",
        10000,
    )

    for task in tasks:
        contact_id = str(task.get("WhoId") or "")
        item = result.get(contact_id)
        if not item:
            continue
        # Campaign Manager's own Outlook send Tasks are not external engagement:
        # they must not suppress the next scheduled follow-up in the same cadence.
        subject = str(task.get("Subject") or "")
        if subject.startswith("[CM-OUTLOOK:"):
            continue
        task_date = task.get("ActivityDate") or task.get("CreatedDate")
        subtype = str(task.get("TaskSubtype") or "").lower()
        if subtype == "call":
            item["call_engaged"] = True
            item["last_call_at"] = _newest(item["last_call_at"], task_date)
        elif subtype == "email":
            item["email_engaged"] = True
            item["last_email_at"] = _newest(item["last_email_at"], task_date)
        else:
            item["task_engaged"] = True
            item["last_task_at"] = _newest(item["last_task_at"], task_date)

    message_ids = sorted({
        str(relation.get("EmailMessageId"))
        for relation in relations if relation.get("EmailMessageId")
    })
    if message_ids:
        message_by_id = {}
        for offset in range(0, len(message_ids), 100):
            batch = message_ids[offset:offset + 100]
            messages = await client.query_all(
                "SELECT Id, MessageDate, CreatedDate FROM EmailMessage WHERE Id IN " + soql_in(batch) +
                " ORDER BY MessageDate DESC LIMIT 10000",
                10000,
            )
            message_by_id.update({str(message["Id"]): message for message in messages if message.get("Id")})
        for relation in relations:
            contact_id = str(relation.get("RelationId") or "")
            message_id = str(relation.get("EmailMessageId") or "")
            item = result.get(contact_id)
            message = message_by_id.get(message_id)
            if not item or not message:
                continue
            item["email_engaged"] = True
            item["last_email_at"] = _newest(
                item["last_email_at"],
                message.get("MessageDate") or message.get("CreatedDate"),
            )
    return result
