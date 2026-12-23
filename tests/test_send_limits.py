from datetime import datetime, timezone
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from app.db import Base
from app.models import User
from app.send_limits import reserve_daily_send_quota

def make_session():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    db = factory()
    user = User(
        salesforce_user_id="005000000000001AAA", salesforce_org_id="00D000000000001AAA",
        username="ci@example.invalid", display_name="CI User", instance_url="https://example.my.salesforce.com",
        access_token_enc="encrypted-token", refresh_token_enc=None,
    )
    db.add(user); db.commit(); db.refresh(user)
    return engine, db, user

def test_daily_quota_reservations_stop_at_limit(monkeypatch):
    engine, db, user = make_session()
    try:
        monkeypatch.setattr("app.send_limits.settings.email_daily_limit", 3)
        now = datetime(2026, 12, 23, 5, 0, tzinfo=timezone.utc)
        assert reserve_daily_send_quota(db, user.id, now)[0] is True
        assert reserve_daily_send_quota(db, user.id, now)[0] is True
        allowed, remaining, local_date = reserve_daily_send_quota(db, user.id, now)
        assert allowed is True
        assert remaining == 0
        assert local_date == "2026-12-23"
        allowed, remaining, _ = reserve_daily_send_quota(db, user.id, now)
        assert allowed is False
        assert remaining == 0
    finally:
        db.close(); engine.dispose()
