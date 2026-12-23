import hashlib
import json
import uuid
from fastapi import APIRouter, Request, HTTPException
from sqlalchemy.exc import IntegrityError
from app.config import settings
from app.db import SessionLocal
from app.models import ActivityEvent, Campaign, CampaignContact, User
from app.integrations import verify_orum_signature, verify_reply_webhook

router=APIRouter()

@router.post("/webhooks/orum")
async def orum_webhook(request: Request):
    if not settings.orum_enabled or not settings.orum_webhook_signing_key:
        raise HTTPException(503,"Orum webhook is disabled or not configured.")
    raw=await request.body()
    if len(raw)>512*1024: raise HTTPException(413,"Webhook payload exceeds 512 KB.")
    if not verify_orum_signature(raw,request.headers.get("x-webhook-signature"),settings.orum_webhook_signing_key):
        raise HTTPException(401,"Invalid or expired Orum signature.")
    try: payload=json.loads(raw)
    except ValueError: raise HTTPException(400,"Invalid JSON payload.")
    event=payload.get("event") or payload.get("type")
    if event!="call-disposition-added": return {"received":True,"ignored":True}
    def get(*keys):
        for key in keys:
            if payload.get(key) not in (None,""): return payload[key]
        for value in payload.values():
            if isinstance(value,dict):
                for key in keys:
                    if value.get(key) not in (None,""): return value[key]
        return None
    campaign_id=get("CampaignManagerCampaignId","Campaign Manager Campaign ID","campaignManagerCampaignId")
    contact_id=get("SalesforceContactId","Salesforce Contact ID","salesforceContactId")
    if not campaign_id or not contact_id: raise HTTPException(422,"Orum event is missing campaign/contact correlation IDs.")
    event_id=str(get("eventId","id") or hashlib.sha256(raw).hexdigest())
    with SessionLocal() as db:
        campaign=db.get(Campaign,str(campaign_id))
        if not campaign or campaign.channel!="CALL": raise HTTPException(404,"Calling campaign not found.")
        contact=db.query(CampaignContact).filter_by(campaign_id=campaign.id,salesforce_contact_id=str(contact_id)).one_or_none()
        if not contact: raise HTTPException(409,"Contact is not in this calling campaign.")
        owner=db.get(User,campaign.user_id)
        activity=ActivityEvent(user_id=owner.id,campaign_id=campaign.id,provider="ORUM",external_id=event_id,
            salesforce_contact_id=str(contact_id),event_type=str(get("disposition") or "call_disposition"),payload=payload,sync_status="PENDING")
        db.add(activity)
        try: db.commit()
        except IntegrityError:
            db.rollback()
            return {"received":True,"duplicate":True}
        contact.call_status="COMPLETED"; db.commit()
    return {"received":True,"campaign_id":str(campaign_id),"contact_id":str(contact_id),"sync_status":"PENDING"}

@router.post("/webhooks/reply")
async def reply_webhook(request: Request):
    if not settings.reply_io_webhook_secret: raise HTTPException(503,"REPLY_IO_WEBHOOK_SECRET is not configured.")
    raw=await request.body()
    if len(raw)>1024*1024: raise HTTPException(413,"Webhook payload exceeds 1 MB.")
    if not verify_reply_webhook(raw,request.headers.get("x-reply-signature")):
        raise HTTPException(401,"Invalid Reply.io webhook signature.")
    try: payload=json.loads(raw)
    except ValueError: raise HTTPException(400,"Invalid JSON payload.")
    event_type=str(payload.get("event") or payload.get("type") or payload.get("eventType") or "unknown")
    event_id=str(payload.get("id") or payload.get("eventId") or hashlib.sha256(raw).hexdigest())
    contact=payload.get("contact") if isinstance(payload.get("contact"),dict) else {}
    email=payload.get("email") or contact.get("email")
    with SessionLocal() as db:
        users=db.query(User).all()
        stored=0
        for user in users:
            db.add(ActivityEvent(user_id=user.id,provider="REPLY_IO",external_id=event_id,contact_email=email,event_type=event_type,payload=payload,sync_status="PENDING"))
            try: db.flush(); stored+=1
            except IntegrityError:
                db.rollback()
                return {"received":True,"duplicate":True}
        db.commit()
    return {"received":True,"stored":stored,"event_type":event_type}
