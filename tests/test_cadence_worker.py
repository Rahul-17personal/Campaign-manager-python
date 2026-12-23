from datetime import datetime, timedelta, timezone
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from app.db import Base
from app.models import User, Campaign, CampaignContact, CampaignCadence, CampaignRun, EmailSendLog
from app import cadence_worker

def make_database(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr(cadence_worker, "SessionLocal", factory)
    db = factory()
    user = User(
        salesforce_user_id="005000000000001AAA", salesforce_org_id="00D000000000001AAA",
        username="worker@example.invalid", display_name="Worker", instance_url="https://example.my.salesforce.com",
        access_token_enc="token",
    )
    db.add(user); db.flush()
    campaign = Campaign(user_id=user.id, owner_salesforce_user_id=user.salesforce_user_id,
        name="CI campaign", channel="EMAIL", status="READY", lookback_days=90)
    db.add(campaign); db.flush()
    contact = CampaignContact(campaign_id=campaign.id, salesforce_contact_id="003000000000001AAA",
        email="person@example.com", mobile_phone="+12025550100", email_status="NOT_SENT")
    db.add(contact); db.flush()
    cadence = CampaignCadence(campaign_id=campaign.id, status="ACTIVE", frequency="DAILY", interval=1,
        days_of_week=[], send_time="10:00", time_zone="Asia/Kolkata", start_date="2026-12-23",
        max_runs=3, run_count=0, next_run_at=datetime.now(timezone.utc)-timedelta(minutes=1),
        email_config={"subject":"Hello","html":"<p>Hello</p>","cc":[],"bcc":[],"attachments":[]})
    db.add(cadence); db.commit()
    return engine, factory, user, campaign, contact, cadence

def test_due_cadence_is_claimed_only_once(monkeypatch):
    engine, factory, user, campaign, contact, cadence = make_database(monkeypatch)
    try:
        now = datetime.now(timezone.utc)
        run_id = cadence_worker.claim_due_cadence(cadence.id, now)
        assert run_id
        assert cadence_worker.claim_due_cadence(cadence.id, now) is None
        with factory() as db:
            refreshed = db.get(CampaignCadence, cadence.id)
            run = db.get(CampaignRun, run_id)
            assert refreshed.status == "RUNNING"
            assert refreshed.lease_owner == cadence_worker.WORKER_ID
            assert run.status == "RUNNING"
    finally:
        engine.dispose()

def test_stale_worker_recovery_marks_delivery_unknown_and_pauses(monkeypatch):
    engine, factory, user, campaign, contact, cadence = make_database(monkeypatch)
    try:
        now = datetime.now(timezone.utc)
        with factory() as db:
            saved = db.get(CampaignCadence, cadence.id)
            saved.status = "RUNNING"
            saved.last_run_started_at = now - timedelta(minutes=40)
            saved.lease_owner = "dead-worker"
            saved.lease_expires_at = now - timedelta(minutes=20)
            saved.next_run_at = None
            db.add(CampaignRun(campaign_id=campaign.id, cadence_id=cadence.id, run_number=1,
                trigger="CADENCE", status="RUNNING", started_at=now-timedelta(minutes=40)))
            saved_contact = db.query(CampaignContact).filter_by(campaign_id=campaign.id).one()
            saved_contact.email_status = "SENDING"
            db.add(EmailSendLog(attempt_key="stale-attempt", user_id=user.id, campaign_id=campaign.id,
                salesforce_contact_id=contact.salesforce_contact_id, local_date="2026-12-23",
                timezone="Asia/Kolkata", status="SENDING", created_at=now-timedelta(minutes=30)))
            db.commit()
        assert cadence_worker.recover_stale_cadences() == 1
        with factory() as db:
            saved = db.get(CampaignCadence, cadence.id)
            saved_contact = db.query(CampaignContact).filter_by(campaign_id=campaign.id).one()
            send = db.query(EmailSendLog).filter_by(attempt_key="stale-attempt").one()
            run = db.query(CampaignRun).filter_by(cadence_id=cadence.id).one()
            assert saved.status == "PAUSED"
            assert saved.lease_owner is None
            assert saved_contact.email_status == "UNKNOWN"
            assert send.status == "UNKNOWN"
            assert run.status == "PARTIAL"
    finally:
        engine.dispose()
