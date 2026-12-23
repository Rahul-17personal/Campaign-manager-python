import hashlib
import json
import re
from datetime import datetime, timezone
from app.salesforce import SalesforceClient, soql_literal

def _key(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", value.lower())

def _find(obj, names, depth=0):
    if not isinstance(obj, dict) or depth > 6:
        return None
    wanted = {_key(name) for name in names}
    for name, value in obj.items():
        if _key(str(name)) in wanted and value not in (None, ""):
            return value
    for value in obj.values():
        found = _find(value, names, depth + 1)
        if found not in (None, ""):
            return found
    return None

def parse_orum_call(payload: dict) -> dict | None:
    if str(_find(payload, ["event"]) or "") != "call-disposition-added":
        return None
    campaign_id = str(_find(payload, ["CampaignManagerCampaignId", "Campaign Manager Campaign ID", "CM Campaign ID"]) or "")
    contact_id = str(_find(payload, ["SalesforceContactId", "Salesforce Contact ID", "Contact Salesforce ID"]) or "")
    if not re.fullmatch(r"[0-9a-f-]{36}", campaign_id, re.I):
        raise ValueError("Orum event is missing CampaignManagerCampaignId from the imported CSV.")
    if not re.fullmatch(r"[A-Za-z0-9]{15}(?:[A-Za-z0-9]{3})?", contact_id):
        raise ValueError("Orum event is missing a valid SalesforceContactId.")
    occurred_raw = _find(payload, ["datetime", "call datetime", "call date", "timestamp", "occurredAt"])
    occurred = None
    if isinstance(occurred_raw, (int, float)):
        stamp = occurred_raw / 1000 if occurred_raw > 1_000_000_000_000 else occurred_raw
        occurred = datetime.fromtimestamp(stamp, tz=timezone.utc)
    elif isinstance(occurred_raw, str):
        try:
            occurred = datetime.fromisoformat(occurred_raw.replace("Z", "+00:00"))
            if occurred.tzinfo is None:
                occurred = occurred.replace(tzinfo=timezone.utc)
        except ValueError:
            occurred = None
    occurred = occurred or datetime.now(timezone.utc)
    duration_raw = _find(payload, ["call duration", "duration seconds", "call duration seconds", "duration"])
    try:
        duration = max(0, round(float(duration_raw))) if duration_raw is not None else None
    except (ValueError, TypeError):
        duration = None
    call = {
        "campaign_id": campaign_id, "contact_id": contact_id,
        "account_id": _find(payload, ["SalesforceAccountId", "Salesforce Account ID"]),
        "salesforce_campaign_id": _find(payload, ["SalesforceCampaignId", "Salesforce Campaign ID"]),
        "mobile_phone": str(_find(payload, ["prospect phone number", "mobile phone", "mobile", "phone"]) or "")[:80],
        "occurred_at": occurred,
        "disposition": str(_find(payload, ["disposition", "call disposition", "call result", "result"]) or "Disposition not provided")[:255],
        "duration_seconds": duration,
        "notes": str(_find(payload, ["notes", "call notes"]) or "")[:4000],
        "objections": str(_find(payload, ["objections", "objection"]) or "")[:2000],
        "recording_url": str(_find(payload, ["recording URL", "recording link"]) or "")[:2000],
        "transcript": str(_find(payload, ["call transcript", "transcript"]) or "")[:12000],
        "direction": str(_find(payload, ["inbound or outbound call", "call direction", "direction"]) or "")[:40],
    }
    serializable = {k: v.isoformat() if isinstance(v, datetime) else v for k, v in call.items()}
    call["event_key"] = hashlib.sha256(json.dumps(serializable, sort_keys=True).encode()).hexdigest()
    return call

def _picklist(field: dict | None, preferred: str):
    values = [item for item in (field or {}).get("picklistValues", []) if item.get("active")]
    return next((item["value"] for item in values if item["value"].lower() == preferred.lower()), None) or next((item["value"] for item in values if item.get("defaultValue")), None) or (values[0]["value"] if values else None)

async def create_or_reuse_orum_task(sf: SalesforceClient, campaign, call: dict) -> tuple[str, bool]:
    description = "\n".join([
        "[Orum] Campaign: " + campaign.name,
        "Disposition: " + call["disposition"],
        "Call time: " + call["occurred_at"].isoformat(),
        "Duration: " + (str(call["duration_seconds"]) + " seconds" if call["duration_seconds"] is not None else "Not provided"),
        "Direction: " + call["direction"],
        "Notes: " + call["notes"],
        "Objections: " + call["objections"],
        "Recording: " + call["recording_url"],
        "Transcript: " + call["transcript"],
        "Orum event key: " + call["event_key"],
    ])[:30000]
    task_info = await sf.describe("Task")
    fields = {f["name"]: f for f in task_info.get("fields", [])}
    required = [name for name in ["Subject", "WhoId", "Status"] if not fields.get(name, {}).get("createable")]
    if required:
        raise RuntimeError("Salesforce Task create access is missing: " + ", ".join(required))
    completed = next((p["value"] for p in fields["Status"].get("picklistValues", []) if p.get("active") and p["value"].lower() == "completed"), None)
    if not completed:
        raise RuntimeError("Salesforce Task Status must have an active Completed value.")
    if fields.get("Description"):
        try:
            existing = await sf.query_all("SELECT Id, Description FROM Task WHERE WhoId = " + soql_literal(call["contact_id"]) + " AND Subject LIKE '%[Orum]%' ORDER BY CreatedDate DESC LIMIT 50", 50)
            marker = "Orum event key: " + call["event_key"]
            for task in existing:
                if marker in str(task.get("Description") or ""):
                    return task["Id"], False
        except Exception:
            pass
    values = {
        "Subject": ("[Orum] " + campaign.name + " - " + call["disposition"])[:255],
        "WhoId": call["contact_id"],
        "Status": completed,
    }
    task_type = _picklist(fields.get("Type"), "Call")
    if fields.get("Type", {}).get("createable") and task_type:
        values["Type"] = task_type
    call_type = _picklist(fields.get("CallType"), "Inbound" if "inbound" in call["direction"].lower() else "Outbound")
    if fields.get("CallType", {}).get("createable") and call_type:
        values["CallType"] = call_type
    if fields.get("CallDisposition", {}).get("createable"):
        values["CallDisposition"] = call["disposition"]
    if fields.get("CallDurationInSeconds", {}).get("createable") and call["duration_seconds"] is not None:
        values["CallDurationInSeconds"] = call["duration_seconds"]
    if fields.get("ActivityDate", {}).get("createable"):
        values["ActivityDate"] = call["occurred_at"].date().isoformat()
    if fields.get("OwnerId", {}).get("createable") and campaign.owner_salesforce_user_id:
        values["OwnerId"] = campaign.owner_salesforce_user_id
    if fields.get("WhatId", {}).get("createable") and call.get("account_id") and "Account" in fields["WhatId"].get("referenceTo", []):
        values["WhatId"] = call["account_id"]
    if fields.get("Description", {}).get("createable"):
        values["Description"] = description[:fields["Description"].get("length") or 32000]
    created = await sf.create("Task", values)
    if not created or not created.get("id"):
        raise RuntimeError("Salesforce did not confirm the Orum Task.")
    return created["id"], True
