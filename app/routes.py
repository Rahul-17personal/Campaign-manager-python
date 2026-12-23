import hashlib
import json
import secrets
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, Request, Query
from fastapi.responses import RedirectResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from app.config import settings
from app.db import get_db
from app.models import User, Campaign, CampaignContact, ActivityEvent
from app.security import current_user, encrypt_token, decrypt_token
from app.salesforce import make_pkce, authorization_url, exchange_code, login_user, SalesforceClient, valid_field, soql_literal
from app.eligibility import validate_contacts
from app.integrations import send_power_automate, ReplyClient
from app.reply_sync import ingest_reply_activity, stable_event_hash

router = APIRouter()

def require_user(request: Request, db: Session) -> User:
    user = current_user(request, db)
    if not user:
        raise HTTPException(401, "Sign in with Salesforce to continue.")
    return user

class CampaignCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    channel: str = "EMAIL"
    contact_ids: list[str] = Field(min_length=1, max_length=50)
    filters: dict = Field(default_factory=dict)
    lookback_days: int = Field(default=90, ge=1, le=3650)

class EmailSend(BaseModel):
    subject: str = Field(min_length=1, max_length=255)
    html: str = Field(min_length=1, max_length=50000)
    cc: list[str] = Field(default_factory=list, max_length=10)
    bcc: list[str] = Field(default_factory=list, max_length=10)

@router.get("/auth/salesforce/login")
async def salesforce_login(request: Request):
    if not settings.salesforce_client_id:
        raise HTTPException(503, "Set SALESFORCE_CLIENT_ID in .env first.")
    verifier, challenge = make_pkce()
    state = secrets.token_urlsafe(32)
    request.session["sf_oauth_state"] = state
    request.session["sf_pkce_verifier_enc"] = encrypt_token(verifier)
    return RedirectResponse(authorization_url(state, challenge))

@router.get("/auth/salesforce/callback")
async def salesforce_callback(request: Request, code: str | None = None, state: str | None = None, error: str | None = None, db: Session = Depends(get_db)):
    if error:
        raise HTTPException(400, "Salesforce authorization was not completed: " + error)
    expected = request.session.pop("sf_oauth_state", None)
    verifier = decrypt_token(request.session.pop("sf_pkce_verifier_enc", None))
    if not expected or not state or not secrets.compare_digest(expected,state) or not verifier or not code:
        raise HTTPException(400, "Invalid or expired Salesforce OAuth state. Try signing in again.")
    user = await login_user(db, await exchange_code(code, verifier))
    request.session.clear()
    request.session["user_id"] = user.id
    return RedirectResponse("/", status_code=303)

@router.post("/auth/logout")
async def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/", status_code=303)

@router.get("/api/me")
async def me(request: Request, db: Session = Depends(get_db)):
    user = current_user(request,db)
    if not user: return {"authenticated":False}
    return {"authenticated":True,"name":user.display_name or user.username,"salesforce_user_id":user.salesforce_user_id}

@router.get("/api/accounts/overview")
async def accounts_overview(request: Request, industry: str = "", country: str = "", state: str = "", time_zone: str = "", hq_region: str = "", limit: int = Query(100,ge=1,le=200), db: Session = Depends(get_db)):
    user=require_user(request,db); sf=SalesforceClient(user,db); clauses=[]
    for value, field in [(industry,settings.sf_account_industry_field),(country,settings.sf_account_country_field),(state,settings.sf_account_state_field),(time_zone,settings.sf_account_time_zone_field),(hq_region,settings.sf_account_hq_region_field)]:
        if value.strip(): clauses.append(f"{valid_field(field)} = {soql_literal(value.strip())}")
    fields=list(dict.fromkeys(["Id","Name",valid_field(settings.sf_account_industry_field),valid_field(settings.sf_account_country_field),valid_field(settings.sf_account_state_field),valid_field(settings.sf_account_time_zone_field),valid_field(settings.sf_account_hq_region_field)]))
    soql="SELECT "+", ".join(fields)+" FROM Account"
    if clauses: soql+=" WHERE "+" AND ".join(clauses)
    soql+=" ORDER BY Name LIMIT "+str(limit)
    try: result=await sf.query(soql)
    except Exception as exc: raise HTTPException(502,str(exc))
    return {"total_size":result.get("totalSize",0),"records":result.get("records",[]),"next_records_url":result.get("nextRecordsUrl")}

@router.get("/api/contacts/search")
async def contacts_search(request: Request, account_id: str = "", search: str = "", limit: int = Query(100,ge=1,le=200), db: Session = Depends(get_db)):
    user=require_user(request,db); sf=SalesforceClient(user,db); clauses=[]
    if account_id: clauses.append("AccountId = "+soql_literal(account_id))
    if search.strip():
        needle=search.strip().replace("\\","\\\\").replace("'","\\'")
        clauses.append("(Name LIKE '%"+needle+"%' OR Email LIKE '%"+needle+"%')")
    soql="SELECT Id, AccountId, Name, FirstName, LastName, Email, Phone, MobilePhone, HasOptedOutOfEmail, DoNotCall, Account.Name, Account.Industry FROM Contact"
    if clauses: soql+=" WHERE "+" AND ".join(clauses)
    soql+=" ORDER BY Name LIMIT "+str(limit)
    try: result=await sf.query(soql)
    except Exception as exc: raise HTTPException(502,str(exc))
    return {"total_size":result.get("totalSize",0),"records":result.get("records",[]),"next_records_url":result.get("nextRecordsUrl")}

@router.post("/api/campaigns")
async def create_campaign(body: CampaignCreate, request: Request, db: Session = Depends(get_db)):
    user=require_user(request,db); channel=body.channel.upper()
    if channel not in {"EMAIL","CALL"}: raise HTTPException(422,"Channel must be EMAIL or CALL.")
    try: eligible,excluded=await validate_contacts(SalesforceClient(user,db),body.contact_ids,channel,body.lookback_days)
    except Exception as exc: raise HTTPException(422,str(exc))
    if excluded: return JSONResponse(status_code=409,content={"message":"Selection did not pass eligibility validation.","eligible":eligible,"excluded":excluded})
    campaign=Campaign(user_id=user.id,owner_salesforce_user_id=user.salesforce_user_id,name=body.name.strip(),channel=channel,filters=body.filters,lookback_days=body.lookback_days,status="READY")
    db.add(campaign); db.flush()
    for item in eligible:
        db.add(CampaignContact(campaign_id=campaign.id,salesforce_contact_id=item["salesforce_contact_id"],salesforce_account_id=item.get("salesforce_account_id"),first_name=item.get("first_name"),last_name=item.get("last_name"),email=item.get("email"),phone=item.get("phone"),mobile_phone=item.get("mobile_phone")))
    db.commit()
    return {"id":campaign.id,"name":campaign.name,"channel":campaign.channel,"status":campaign.status,"contacts":len(eligible)}

@router.get("/api/campaigns")
async def list_campaigns(request: Request, db: Session = Depends(get_db)):
    user=require_user(request,db)
    return [{"id":c.id,"name":c.name,"channel":c.channel,"status":c.status,"contacts":len(c.contacts),"created_at":c.created_at.isoformat()} for c in db.query(Campaign).filter_by(user_id=user.id).order_by(Campaign.created_at.desc()).all()]

@router.post("/api/campaigns/{campaign_id}/send")
async def send_campaign(campaign_id: str, body: EmailSend, request: Request, db: Session = Depends(get_db)):
    user=require_user(request,db); campaign=db.query(Campaign).filter_by(id=campaign_id,user_id=user.id).one_or_none()
    if not campaign: raise HTTPException(404,"Campaign not found.")
    if campaign.channel!="EMAIL": raise HTTPException(409,"Email sending is disabled for calling campaigns.")
    try: eligible,excluded=await validate_contacts(SalesforceClient(user,db),[c.salesforce_contact_id for c in campaign.contacts],"EMAIL",campaign.lookback_days)
    except Exception as exc: raise HTTPException(422,str(exc))
    if excluded: return JSONResponse(status_code=409,content={"message":"Eligibility changed; sending was blocked.","excluded":excluded})
    contacts={x["salesforce_contact_id"]:x for x in eligible}; accepted=failed=0
    for c in campaign.contacts:
        if c.email_status=="ACCEPTED": continue
        c.email_status="SENDING"; db.commit()
        item=contacts[c.salesforce_contact_id]
        try:
            response=await send_power_automate({"action":"send","to":item["email"],"subject":body.subject,"html":body.html,"cc":body.cc,"bcc":body.bcc,"attachments":[]})
            if response.get("accepted") is not True: raise RuntimeError("Flow did not confirm Outlook accepted the message.")
            c.email_status="ACCEPTED"; c.last_error=None; accepted+=1
        except Exception as exc:
            c.email_status="FAILED"; c.last_error=str(exc)[:1000]; failed+=1
        db.commit()
    return {"accepted_count":accepted,"failed_count":failed}

@router.post("/api/campaigns/{campaign_id}/sync-salesforce")
async def sync_campaign(campaign_id: str, request: Request, db: Session = Depends(get_db)):
    user=require_user(request,db); campaign=db.query(Campaign).filter_by(id=campaign_id,user_id=user.id).one_or_none()
    if not campaign: raise HTTPException(404,"Campaign not found.")
    sf=SalesforceClient(user,db)
    try:
        if not campaign.salesforce_campaign_id:
            created=await sf.create("Campaign",{"Name":campaign.name,"Type":"Other","Status":"In Progress"})
            campaign.salesforce_campaign_id=created["id"]
        member_rows=[{"CampaignId":campaign.salesforce_campaign_id,"ContactId":c.salesforce_contact_id,"Status":"Sent" if c.email_status=="ACCEPTED" else "Responded"} for c in campaign.contacts]
        results=await sf.composite_create("CampaignMember",member_rows)
        campaign.sync_status="COMPLETED" if all(x.get("success") for x in results) else "PARTIAL"
        db.commit()
    except Exception as exc:
        campaign.sync_status="FAILED"; db.commit()
        raise HTTPException(502,"Salesforce sync failed: "+str(exc))
    return {"salesforce_campaign_id":campaign.salesforce_campaign_id,"sync_status":campaign.sync_status,"results":results}

@router.get("/api/campaigns/{campaign_id}/orum.csv")
async def orum_export(campaign_id: str, request: Request, db: Session = Depends(get_db)):
    user=require_user(request,db); campaign=db.query(Campaign).filter_by(id=campaign_id,user_id=user.id).one_or_none()
    if not campaign: raise HTTPException(404,"Campaign not found.")
    if campaign.channel!="CALL": raise HTTPException(409,"Only calling campaigns can be exported.")
    import csv, io
    output=io.StringIO(); writer=csv.writer(output)
    writer.writerow(["FirstName","LastName","Phone","Email","SalesforceContactId","SalesforceAccountId","SalesforceCampaignId","CampaignManagerCampaignId"])
    for c in campaign.contacts:
        writer.writerow([c.first_name or "",c.last_name or "",c.mobile_phone or "",c.email or "",c.salesforce_contact_id,c.salesforce_account_id or "",campaign.salesforce_campaign_id or "",campaign.id])
    content=output.getvalue()
    return StreamingResponse(iter([content]),media_type="text/csv",headers={"Content-Disposition":f'attachment; filename="{campaign.id}-orum.csv"'})

@router.get("/api/reports/summary")
async def report_summary(request: Request, db: Session = Depends(get_db)):
    user=require_user(request,db); campaigns=db.query(Campaign).filter_by(user_id=user.id).all()
    return {"campaign_count":len(campaigns),"contact_count":sum(len(c.contacts) for c in campaigns),
      "email_accepted":sum(1 for c in campaigns for x in c.contacts if x.email_status=="ACCEPTED"),
      "email_failed":sum(1 for c in campaigns for x in c.contacts if x.email_status=="FAILED"),
      "campaigns":[{"id":c.id,"name":c.name,"channel":c.channel,"status":c.status,"contacts":len(c.contacts)} for c in campaigns]}

@router.get("/api/integrations/reply/status")
async def reply_status(request: Request, db: Session = Depends(get_db)):
    require_user(request,db)
    try: return {"connected":True,"identity":await ReplyClient().verify()}
    except Exception as exc: return {"connected":False,"error":str(exc)}

@router.post("/api/integrations/reply/sync")
async def reply_sync(request: Request, since: str = Query(...), until: str = Query(...), db: Session = Depends(get_db)):
    user = require_user(request, db)
    try:
        data = await ReplyClient().email_activity(since, until)
    except Exception as exc:
        raise HTTPException(502, "Reply.io activity retrieval failed: " + str(exc))
    items = data.get("items", []) if isinstance(data, dict) else []
    counts = {"stored": 0, "synced": 0, "unmatched": 0, "ambiguous": 0, "failed": 0, "duplicates": 0}
    for item in items:
        if not isinstance(item, dict):
            continue
        external_id = str(item.get("id") or item.get("eventId") or stable_event_hash(item))
        if item.get("isReplied"):
            event_type = "email_replied"
        elif item.get("isBounced"):
            event_type = "email_bounced"
        else:
            event_type = "email_sent"
        email = item.get("email")
        email = email.strip() if isinstance(email, str) and email.strip() else None
        result = await ingest_reply_activity(db=db, user=user, external_id=external_id, event_type=event_type, event_at=item.get("deliveryDate") if isinstance(item.get("deliveryDate"), str) else None, contact_email=email, payload=item)
        if result.get("duplicate"):
            counts["duplicates"] += 1
        else:
            counts["stored"] += 1
            status = result.get("status")
            if status in counts:
                counts[status] += 1
    return {"received": len(items), **counts, "has_more": data.get("hasMore", False) if isinstance(data, dict) else False}
