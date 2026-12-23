from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

def next_cadence_run_at(
    frequency: str,
    interval: int,
    days_of_week: list[int],
    send_time: str,
    time_zone: str,
    start_date: str,
    after: datetime | None = None,
) -> datetime:
    frequency = frequency.upper()
    if frequency not in {"DAILY", "WEEKLY"}:
        raise ValueError("Cadence frequency must be DAILY or WEEKLY.")
    if not isinstance(interval, int) or interval < 1 or interval > 30:
        raise ValueError("Repeat interval must be between 1 and 30.")
    try:
        hour_text, minute_text = send_time.split(":", 1)
        hour, minute = int(hour_text), int(minute_text)
        if len(hour_text) != 2 or len(minute_text) != 2 or not 0 <= hour <= 23 or not 0 <= minute <= 59:
            raise ValueError
    except (ValueError, AttributeError):
        raise ValueError("Send time must use 24-hour HH:MM format.")
    try:
        zone = ZoneInfo(time_zone)
    except (ZoneInfoNotFoundError, TypeError):
        raise ValueError("Select a valid IANA time zone.")
    try:
        start = date.fromisoformat(start_date)
    except (ValueError, TypeError):
        raise ValueError("Start date must use YYYY-MM-DD.")
    if start.isoformat() != start_date:
        raise ValueError("Start date must use YYYY-MM-DD.")
    selected_days = sorted(set(days_of_week or []))
    if frequency == "WEEKLY" and (not selected_days or any(not isinstance(day, int) or day < 0 or day > 6 for day in selected_days)):
        raise ValueError("Select at least one weekday (Sunday=0 through Saturday=6) for a weekly cadence.")
    if frequency == "DAILY" and any(not isinstance(day, int) or day < 0 or day > 6 for day in selected_days):
        raise ValueError("Weekday values must be between 0 and 6.")

    now = after or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    now = now.astimezone(timezone.utc)
    anchor_monday = start - timedelta(days=start.weekday())

    for offset in range(0, 3661):
        candidate_date = start + timedelta(days=offset)
        if frequency == "DAILY" and offset % interval:
            continue
        if frequency == "WEEKLY":
            monday = candidate_date - timedelta(days=candidate_date.weekday())
            weeks_since_start = (monday - anchor_monday).days // 7
            weekday_sunday_zero = (candidate_date.weekday() + 1) % 7
            if weeks_since_start % interval or weekday_sunday_zero not in selected_days:
                continue

        local_naive = datetime.combine(candidate_date, time(hour, minute))
        local_candidate = local_naive.replace(tzinfo=zone, fold=0)
        # Skip wall-clock times that do not exist during a DST spring-forward gap.
        round_trip = local_candidate.astimezone(timezone.utc).astimezone(zone)
        if round_trip.replace(tzinfo=None) != local_naive:
            continue
        candidate_utc = local_candidate.astimezone(timezone.utc)
        if candidate_utc > now:
            return candidate_utc
    raise ValueError("Could not calculate the next cadence date within ten years.")

def cadence_schedule_input(cadence) -> dict:
    return {
        "frequency": cadence.frequency,
        "interval": cadence.interval,
        "days_of_week": cadence.days_of_week or [],
        "send_time": cadence.send_time,
        "time_zone": cadence.time_zone,
        "start_date": cadence.start_date,
    }
