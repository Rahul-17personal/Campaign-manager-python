import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from app.models import User
from app.send_limits import reserve_daily_send_quota

DATABASE_URL = os.getenv("POSTGRES_TEST_DATABASE_URL")

@pytest.mark.integration
@pytest.mark.skipif(not DATABASE_URL, reason="POSTGRES_TEST_DATABASE_URL is not configured.")
def test_postgres_daily_quota_reservation_is_atomic_under_concurrency():
    engine = create_engine(DATABASE_URL, pool_size=20, max_overflow=10, pool_pre_ping=True)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    user_id = None
    try:
        with factory() as db:
            user = User(
                salesforce_user_id="CI-" + os.urandom(8).hex(),
                salesforce_org_id="CI-ORG",
                username="postgres-ci@example.invalid",
                display_name="Postgres CI",
                instance_url="https://example.my.salesforce.com",
                access_token_enc="not-a-real-token",
            )
            db.add(user); db.commit(); db.refresh(user); user_id = user.id

        def reserve(_):
            with factory() as db:
                return reserve_daily_send_quota(db, user_id, datetime(2026, 12, 23, 5, 0, tzinfo=timezone.utc))[0]

        with ThreadPoolExecutor(max_workers=20) as executor:
            outcomes = list(executor.map(reserve, range(65)))
        assert sum(outcomes) == 50
        with factory() as db:
            user_row = db.get(User, user_id)
            assert user_row is not None
    finally:
        if user_id is not None:
            with factory() as db:
                db.query(User).filter_by(id=user_id).delete(synchronize_session=False)
                db.commit()
        engine.dispose()
