import hashlib
import json
import secrets
from fastapi import APIRouter, Request, HTTPException
from sqlalchemy.exc import IntegrityError
from app.config import settings
from app.db import SessionLocal
from app.models import ActivityEvent, Campaign, CampaignContact, User
from app.integrations import verify_orum_signature
from app.reply_sync import ingest_reply_activity
from app.orum_sync import parse_orum_call, create_or_reuse_orum_task

router = APIRouter()

@router.post("/webhooks/orum")
async def orum_webhook(request: Request):
    if not settings.orum_enabled or not settings.orum_webhook_signing_key:
        raise HTTPException(503, "Orum webhook is disabled or not configured.")
    raw = await request.body()
    if len(raw) > 512 * 1024:
        raise HTTPException(413, "Webhook payload exceeds 512 KB.")
    if not verify_orum_signature(raw, request.headers.get("x-webhook-signature"), settings.orum_webhook_signing_key):
        raise HTTPException(401, "Invalid or expired Orum signature.")
    try:
        payload = json.loads(raw)
    except ValueError:
        raise HTTPException(400, "Invalid JSON payload.")
    if not isinstance(payload, dict):
        raise HTTPException(400, "Orum payload must be a JSON object.")
    try:
        call = parse_orum_call(payload)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    if call is None:
        return {"received": True, "ignored": True}
    with SessionLocal() as db:
        campaign = db.get(Campaign, call["campaign_id"])
        if not campaign or campaign.channel != "CALL":
            raise HTTPException(404, "Calling campaign not found.")
        if call.get("salesforce_campaign_id") and campaign.salesforce_campaign_id and call["salesforce_campaign_id"] != campaign.salesforce_campaign_id:
            raise HTTPException(409, "Orum Salesforce Campaign ID does not match the saved campaign.")
        contact = db.query(CampaignContact).filter_by(campaign_id=campaign.id, salesforce_contact_id=call["contact_id"]).one_or_none()
        if not contact:
            raise HTTPException(409, "Contact is not a member of the referenced calling campaign.")
        if call.get("mobile_phone") and contact.mobile_phone and "".join(ch for ch in call["mobile_phone"] if ch.isdigit()) != "".join(ch for ch in contact.mobile_phone if ch.isdigit()):
            raise HTTPException(409, "Phone number in the Orum event does not match the saved Salesforce MobilePhone.")
        if not call.get("account_id"):
            call["account_id"] = contact.salesforce_account_id
        owner = db.get(User, campaign.user_id)
        if owner is None:
            raise HTTPException(409, "Salesforce campaign owner no longer exists.")
        activity = db.query(ActivityEvent).filter_by(provider="ORUM", external_id=call["event_key"]).one_or_none()
        if activity and activity.sync_status == "SYNCED":
            return {"received": True, "duplicate": True, "salesforce_task_id": activity.salesforce_task_id}
        if activity is None:
            activity = ActivityEvent(user_id=owner.id, campaign_id=campaign.id, provider="ORUM", external_id=call["event_key"], salesforce_contact_id=call["contact_id"], event_type="call_disposition", event_at=call["occurred_at"], payload=payload, sync_status="PENDING")
            db.add(activity)
            db.commit()
        try:
            task_id, created = await create_or_reuse_orum_task(SalesforceClient(owner, db), campaign, call)
            activity.salesforce_contact_id = call["contact_id"]
            activity.salesforce_task_id = task_id
            activity.sync_status = "SYNCED"
            contact.call_status = "COMPLETED"
            db.commit()
        except Exception as exc:
            activity.sync_status = "FAILED"
            activity.payload = {**payload, "_sync_error": str(exc)[:1000]}
            db.commit()
            raise HTTPException(502, "Orum event was received but Salesforce Task synchronization failed: " + str(exc))
    return {"received": True, "campaign_id": campaign.id, "contact_id": call["contact_id"], "salesforce_task_id": task_id, "task_created": created, "sync_status": "SYNCED"}
@router.post("/webhooks/reply/{secret}")
async def reply_webhook(secret: str, request: Request):
    configured_secret = settings.reply_io_webhook_secret.strip()
    if not configured_secret:
        raise HTTPException(503, "REPLY_IO_WEBHOOK_SECRET is not configured.")
    if not secrets.compare_digest(secret, configured_secret):
        raise HTTPException(404, "Webhook endpoint not found.")
    raw = await request.body()
    if len(raw) > 1024 * 1024:
        raise HTTPException(413, "Webhook payload exceeds 1 MB.")
    try:
        payload = json.loads(raw)
    except ValueError:
        raise HTTPException(400, "Invalid JSON payload.")
    if not isinstance(payload, dict):
        raise HTTPException(400, "Reply.io webhook payload must be a JSON object.")
    event = payload.get("event")
    contact_fields = payload.get("contact_fields")
    if not isinstance(event, dict) or not isinstance(contact_fields, dict):
        raise HTTPException(422, "Reply.io payload must include event and contact_fields objects.")
    event_id = str(event.get("id") or "").strip()
    event_type = str(event.get("type") or "").strip().lower()
    event_at = event.get("date")
    email = contact_fields.get("email")
    if not event_id or not event_type:
        raise HTTPException(422, "Reply.io event.id and event.type are required.")
    email = email.strip() if isinstance(email, str) and email.strip() else None
    with SessionLocal() as db:
        campaign = None
        owner = None
        if email:
            match = (db.query(Campaign, User)
                .join(CampaignContact, CampaignContact.campaign_id == Campaign.id)
                .join(User, User.id == Campaign.user_id)
                .filter(CampaignContact.email.ilike(email))
                .order_by(Campaign.created_at.desc()).first())
            if match:
                campaign, owner = match
        if owner is None:
            owner = db.query(User).order_by(User.id.asc()).first()
        if owner is None:
            return {"received": True, "stored": False, "reason": "No Salesforce-connected Campaign Manager user exists yet."}
        result = await ingest_reply_activity(db=db, user=owner, external_id=event_id, event_type=event_type, event_at=event_at if isinstance(event_at, str) else None, contact_email=email, payload=payload)
        if campaign and not result.get("duplicate"):
            activity = db.query(ActivityEvent).filter_by(provider="REPLY_IO", external_id=event_id).one_or_none()
            if activity and activity.campaign_id is None:
                activity.campaign_id = campaign.id
                db.commit()
    return {"received": True, "event_id": event_id, "event_type": event_type, "duplicate": result.get("duplicate", False), "sync_status": result.get("status"), "salesforce_task_id": result.get("salesforce_task_id")}