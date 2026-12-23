from datetime import datetime, timezone
import pytest
from app.cadence_schedule import next_cadence_run_at

def test_daily_cadence_uses_configured_timezone():
    after = datetime(2026, 12, 23, 4, 0, tzinfo=timezone.utc)
    result = next_cadence_run_at("DAILY", 1, [], "10:00", "Asia/Kolkata", "2026-12-23", after)
    assert result == datetime(2026, 12, 23, 4, 30, tzinfo=timezone.utc)

def test_daily_interval_skips_days_from_start_date():
    after = datetime(2026, 12, 23, 5, 0, tzinfo=timezone.utc)
    result = next_cadence_run_at("DAILY", 2, [], "10:00", "Asia/Kolkata", "2026-12-23", after)
    assert result == datetime(2026, 12, 25, 4, 30, tzinfo=timezone.utc)

def test_weekly_cadence_uses_sunday_zero_weekday_values():
    after = datetime(2026, 12, 23, 0, 0, tzinfo=timezone.utc)
    result = next_cadence_run_at("WEEKLY", 1, [5], "10:00", "Asia/Kolkata", "2026-12-23", after)
    assert result == datetime(2026, 12, 25, 4, 30, tzinfo=timezone.utc)

def test_weekly_interval_respects_anchor_week():
    after = datetime(2026, 12, 23, 0, 0, tzinfo=timezone.utc)
    result = next_cadence_run_at("WEEKLY", 2, [5], "10:00", "Asia/Kolkata", "2026-12-23", after)
    assert result == datetime(2027, 1, 1, 4, 30, tzinfo=timezone.utc)

def test_nonexistent_dst_wall_time_is_skipped():
    after = datetime(2026, 3, 8, 0, 0, tzinfo=timezone.utc)
    result = next_cadence_run_at("DAILY", 1, [], "02:30", "America/New_York", "2026-03-08", after)
    assert result == datetime(2026, 3, 9, 6, 30, tzinfo=timezone.utc)

@pytest.mark.parametrize("args", [
    ("DAILY", 0, [], "10:00", "Asia/Kolkata", "2026-12-23"),
    ("MONTHLY", 1, [], "10:00", "Asia/Kolkata", "2026-12-23"),
    ("DAILY", 1, [], "25:00", "Asia/Kolkata", "2026-12-23"),
    ("WEEKLY", 1, [], "10:00", "Asia/Kolkata", "2026-12-23"),
    ("DAILY", 1, [], "10:00", "Mars/Olympus", "2026-12-23"),
    ("DAILY", 1, [], "10:00", "Asia/Kolkata", "2026-02-30"),
])
def test_invalid_schedule_settings_fail_closed(args):
    with pytest.raises(ValueError):
        next_cadence_run_at(*args)
