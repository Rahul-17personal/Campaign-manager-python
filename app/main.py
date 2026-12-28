import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, Depends, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware
from sqlalchemy.orm import Session
from app.config import settings
from app.db import init_db, get_db
from app.security import current_user
from app.routes import router as app_router
from app.webhooks import router as webhook_router

logging.basicConfig(level=getattr(logging, settings.log_level.upper(), logging.INFO),
                    format="%(asctime)s %(levelname)s %(name)s %(message)s")
templates = Jinja2Templates(directory="app/templates")


@asynccontextmanager
async def lifespan(app: FastAPI):
    if settings.is_production and settings.session_secret.startswith("change-this"):
        raise RuntimeError("Set SESSION_SECRET before production.")
    init_db()
    yield


app = FastAPI(title=settings.app_name, version="0.1.0", lifespan=lifespan)
app.add_middleware(SessionMiddleware, secret_key=settings.session_secret,
                   same_site="lax", https_only=settings.is_production)
app.mount("/static", StaticFiles(directory="app/static"), name="static")
app.include_router(app_router)
app.include_router(webhook_router)


@app.get("/health")
async def health():
    return {"status": "ok", "application": settings.app_name, "environment": settings.app_env}


@app.get("/", response_class=HTMLResponse)
async def dashboard(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    campaigns = []
    if user:
        from app.models import Campaign
        campaigns = db.query(Campaign).filter_by(user_id=user.id).order_by(Campaign.created_at.desc()).limit(10).all()
    return templates.TemplateResponse(request=request, name="dashboard.html",
                                      context={"user": user, "campaigns": campaigns, "settings": settings})


@app.get("/campaigns", response_class=HTMLResponse)
@app.get("/email-campaigns", response_class=HTMLResponse)
async def email_campaigns_page(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    return templates.TemplateResponse(request=request, name="campaigns.html",
                                      context={"user": user, "settings": settings, "channel": "EMAIL"})


@app.get("/calling-campaigns", response_class=HTMLResponse)
async def calling_campaigns_page(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    return templates.TemplateResponse(request=request, name="campaigns.html",
                                      context={"user": user, "settings": settings, "channel": "CALL"})


@app.get("/campaigns/{campaign_id}", response_class=HTMLResponse)
async def campaign_page(campaign_id: str, request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    return templates.TemplateResponse(request=request, name="campaign.html",
                                      context={"user": user, "settings": settings, "campaign_id": campaign_id})


@app.get("/campaigns/{campaign_id}/add-contacts", response_class=HTMLResponse)
async def add_campaign_contacts_page(campaign_id: str, request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if not user:
        return RedirectResponse("/", status_code=303)
    from app.models import Campaign
    campaign = db.query(Campaign).filter_by(id=campaign_id, user_id=user.id).one_or_none()
    if campaign is None:
        raise HTTPException(404, "Campaign not found.")
    if campaign.status == "ARCHIVED":
        raise HTTPException(409, "Restore this campaign before adding contacts.")
    if campaign.cadence and campaign.cadence.status in {"ACTIVE", "RUNNING"}:
        raise HTTPException(409, "Pause the active email cadence before adding contacts.")
    return templates.TemplateResponse(
        request=request,
        name="dashboard.html",
        context={
            "user": user,
            "settings": settings,
            "add_to_campaign": True,
            "existing_campaign_id": campaign.id,
            "existing_campaign_name": campaign.name,
            "existing_campaign_channel": campaign.channel,
            "existing_campaign_contact_ids": [item.salesforce_contact_id for item in campaign.contacts],
            "existing_campaign_max_contacts": settings.max_campaign_audience_contacts,
        },
    )


@app.get("/reports", response_class=HTMLResponse)
async def reports_page(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    return templates.TemplateResponse(request=request, name="reports.html",
                                      context={"user": user, "settings": settings})

@app.get("/about", response_class=HTMLResponse)
async def about_page(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if not user:
        return RedirectResponse("/", status_code=303)
    return templates.TemplateResponse(request=request, name="about.html",
                                      context={"user": user, "settings": settings})
