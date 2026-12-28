from datetime import datetime, timezone
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from app.db import Base
from app.models import User, Campaign, ActivityEvent
from app.routes import _report_payload

def test_report_timeline_aggregates_all_provider_keys():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    db = factory()
    try:
        user = User(
            salesforce_user_id="005000000000001AAA",
            salesforce_org_id="00D000000000001AAA",
            username="report@example.invalid",
            display_name="Report User",
            instance_url="https://example.my.salesforce.com",
            access_token_enc="test-token",
        )
        db.add(user); db.flush()
        campaign = Campaign(
            user_id=user.id, owner_salesforce_user_id=user.salesforce_user_id,
            name="Reporting test", channel="EMAIL", status="READY",
        )
        db.add(campaign); db.flush()
        now = datetime.now(timezone.utc)
        events = [
            ("OUTLOOK", "email_sent", "outlook-1"),
            ("REPLY_IO", "email_opened", "reply-open-1"),
            ("REPLY_IO", "email_replied", "reply-reply-1"),
            ("ORUM", "call_disposition", "orum-1"),
        ]
        for provider, event_type, event_id in events:
            db.add(ActivityEvent(
                user_id=user.id, campaign_id=campaign.id, provider=provider,
                external_id=event_id, event_type=event_type, event_at=now,
                payload={}, sync_status="STORED",
            ))
        db.commit()
        report = _report_payload(user, db, "all")
        assert report["summary"]["email_opened"] == 1
        assert report["summary"]["email_replied"] == 1
        assert report["summary"]["call_events"] == 1
        timeline = report["timeline"]
        assert len(timeline) == 1
        assert timeline[0]["outlook"] == 1
        assert timeline[0]["reply"] == 2
        assert timeline[0]["orum"] == 1
        assert report["providers"] == [
            {"provider": "ORUM", "events": 1},
            {"provider": "OUTLOOK", "events": 1},
            {"provider": "REPLY_IO", "events": 2},
        ]
    finally:
        db.close()
        engine.dispose()


def test_report_payload_filters_campaign_rows_and_active_count_by_period():
    from datetime import timedelta
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    db = factory()
    try:
        user = User(
            salesforce_user_id="005000000000002AAA",
            salesforce_org_id="00D000000000002AAA",
            username="range-report@example.invalid",
            display_name="Range Report User",
            instance_url="https://example.my.salesforce.com",
            access_token_enc="test-token",
        )
        db.add(user)
        db.flush()
        now = datetime.now(timezone.utc)
        recent = Campaign(
            user_id=user.id,
            owner_salesforce_user_id=user.salesforce_user_id,
            name="Recent campaign",
            channel="EMAIL",
            status="READY",
            created_at=now - timedelta(days=2),
        )
        old = Campaign(
            user_id=user.id,
            owner_salesforce_user_id=user.salesforce_user_id,
            name="Old campaign",
            channel="EMAIL",
            status="READY",
            created_at=now - timedelta(days=45),
        )
        db.add_all([recent, old])
        db.commit()

        report = _report_payload(user, db, "7d")

        assert report["summary"]["campaign_count"] == 1
        assert report["summary"]["total_campaign_count"] == 2
        assert report["summary"]["active_campaign_count"] == 1
        assert [row["name"] for row in report["campaigns"]] == ["Recent campaign"]
    finally:
        db.close()
        engine.dispose()
