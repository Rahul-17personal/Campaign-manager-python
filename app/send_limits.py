from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from app.config import settings
from app.models import EmailSendLog, UserDailySendQuota

def local_send_date(now: datetime | None = None) -> tuple[str, str]:
    try:
        zone = ZoneInfo(settings.app_timezone)
    except Exception as exc:
        raise RuntimeError("APP_TIMEZONE must be a valid IANA timezone.") from exc
    current = (now or datetime.now(timezone.utc)).astimezone(zone)
    return current.date().isoformat(), settings.app_timezone

def reserve_daily_send_quota(db, user_id: int, now: datetime | None = None) -> tuple[bool, int, str]:
    local_date, zone_name = local_send_date(now)
    quota = db.query(UserDailySendQuota).filter_by(user_id=user_id, local_date=local_date).one_or_none()
    if quota is None:
        prior = db.query(EmailSendLog).filter(
            EmailSendLog.user_id == user_id,
            EmailSendLog.local_date == local_date,
            EmailSendLog.status.in_(["ACCEPTED", "UNKNOWN", "SENDING"]),
        ).count()
        db.add(UserDailySendQuota(user_id=user_id, local_date=local_date, timezone=zone_name, used_count=prior))
        try:
            db.commit()
        except IntegrityError:
            db.rollback()

    # One conditional UPDATE is the cross-process atomic reservation. It works
    # for SQLite's single-writer locking and for PostgreSQL row-level locking.
    changed = db.execute(
        update(UserDailySendQuota)
        .where(
            UserDailySendQuota.user_id == user_id,
            UserDailySendQuota.local_date == local_date,
            UserDailySendQuota.used_count < settings.email_daily_limit,
        )
        .values(used_count=UserDailySendQuota.used_count + 1, timezone=zone_name)
    ).rowcount
    db.commit()
    used = db.query(UserDailySendQuota).filter_by(user_id=user_id, local_date=local_date).one().used_count
    return changed == 1, max(0, settings.email_daily_limit - used), local_date
