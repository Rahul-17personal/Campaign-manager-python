"""Durable asynchronous audience metrics for Account discovery.

Job state is stored in the application database so polling works across
Uvicorn workers and process restarts do not make a job ID disappear.
The async task itself runs in the web process that accepted the search.
"""
import asyncio
import uuid
from datetime import datetime, timedelta, timezone

from app.db import SessionLocal
from app.models import AudienceMetricsJob, User
from app.salesforce import SalesforceClient, soql_in

_TASKS: dict[str, asyncio.Task] = {}
_BATCH_SIZE = 500
_JOB_RETENTION_DAYS = 2
_JOB_STALE_MINUTES = 15


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: datetime) -> datetime:
    # SQLite returns timezone-naive datetimes even for timezone=True columns.
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _job_snapshot(job: AudienceMetricsJob) -> dict:
    return {
        "job_id": job.id,
        "status": job.status,
        "processed_contacts": int(job.processed_contacts or 0),
        "total_contacts": int(job.total_contacts or 0),
        "progress_percent": int(job.progress_percent or 0),
        "summary": job.summary,
        "error": job.error,
    }


def get_audience_metrics_job(job_id: str, user_id: int) -> dict | None:
    """Read the job from shared database state, scoped to its owning app user."""
    db = SessionLocal()
    try:
        job = db.query(AudienceMetricsJob).filter_by(id=job_id, user_id=user_id).one_or_none()
        if job is None:
            return None

        if job.status in {"queued", "running"}:
            last_update = _as_utc(job.updated_at)
            if _now_utc() - last_update > timedelta(minutes=_JOB_STALE_MINUTES):
                job.status = "failed"
                job.error = (
                    "The audience metrics worker stopped reporting progress. "
                    "Run Find accounts again to start a fresh calculation."
                )
                job.updated_at = _now_utc()
                db.commit()

        return _job_snapshot(job)
    finally:
        db.close()


def start_audience_metrics_job(
    user_id: int,
    contact_soql: str,
    total_contacts: int,
    lookback_days: int,
) -> str:
    """Create a durable job row, then launch its worker in the current event loop."""
    job_id = str(uuid.uuid4())
    db = SessionLocal()
    try:
        retention_cutoff = _now_utc() - timedelta(days=_JOB_RETENTION_DAYS)
        db.query(AudienceMetricsJob).filter(
            AudienceMetricsJob.created_at < retention_cutoff
        ).delete(synchronize_session=False)
        job = AudienceMetricsJob(
            id=job_id,
            user_id=user_id,
            status="queued",
            processed_contacts=0,
            total_contacts=max(0, int(total_contacts)),
            progress_percent=0 if total_contacts else 100,
            summary=None,
            error=None,
        )
        db.add(job)
        db.commit()
    finally:
        db.close()

    task = asyncio.create_task(
        _run_job(job_id, user_id, contact_soql, total_contacts, lookback_days)
    )
    _TASKS[job_id] = task
    return job_id


async def _grouped_task_contacts(
    client: SalesforceClient,
    contact_ids: list[str],
    since: str,
    subtype_filter: str,
) -> set[str]:
    """Return unique Contacts with a matching Task subtype."""
    if not contact_ids:
        return set()
    query = (
        "SELECT WhoId, COUNT(Id) ActivityCount FROM Task "
        "WHERE WhoId IN " + soql_in(contact_ids)
        + " AND CreatedDate >= " + since
        + " AND " + subtype_filter
        + " GROUP BY WhoId"
    )
    rows = await client.query_all(query, 2000)
    return {str(row.get("WhoId")) for row in rows if row.get("WhoId")}


async def _activity_for_batch(client: SalesforceClient, contact_ids: list[str], since: str) -> dict:
    if not contact_ids:
        return {"email": set(), "calls": set(), "tasks": set()}

    # Match the original Next.js implementation exactly:
    # separate Email, Call and Other TaskSubtype aggregates, plus enhanced
    # EmailMessageRelation records. Do not filter by Task.Subject here.
    email_tasks, call_tasks, other_tasks, email_rows = await asyncio.gather(
        _grouped_task_contacts(client, contact_ids, since, "TaskSubtype = 'Email'"),
        _grouped_task_contacts(client, contact_ids, since, "TaskSubtype = 'Call'"),
        _grouped_task_contacts(
            client,
            contact_ids,
            since,
            "(TaskSubtype = null OR TaskSubtype NOT IN ('Email', 'Call'))",
        ),
        client.query_all(
            "SELECT RelationId, COUNT(Id) RelationCount FROM EmailMessageRelation "
            "WHERE RelationId IN " + soql_in(contact_ids)
            + " AND EmailMessageId IN (SELECT Id FROM EmailMessage WHERE CreatedDate >= " + since + ")"
            + " GROUP BY RelationId",
            1000,
        ),
    )

    email = set(email_tasks)
    email.update(str(row.get("RelationId")) for row in email_rows if row.get("RelationId"))
    return {"email": email, "calls": set(call_tasks), "tasks": set(other_tasks)}


async def _run_job(
    job_id: str,
    user_id: int,
    contact_soql: str,
    total_contacts: int,
    lookback_days: int,
) -> None:
    db = SessionLocal()
    try:
        job = db.query(AudienceMetricsJob).filter_by(id=job_id, user_id=user_id).one_or_none()
        if job is None:
            return
        user = db.query(User).filter_by(id=user_id).one_or_none()
        if user is None:
            job.status = "failed"
            job.error = "The Salesforce user for this audience metrics job no longer exists."
            job.updated_at = _now_utc()
            db.commit()
            return

        client = SalesforceClient(user, db)
        job.status = "running"
        job.updated_at = _now_utc()
        db.commit()

        since = (
            (_now_utc() - timedelta(days=lookback_days))
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z")
        )
        page = await client.query(contact_soql)
        global_email: set[str] = set()
        global_calls: set[str] = set()
        global_tasks: set[str] = set()
        global_engaged: set[str] = set()
        account_stats: dict[str, dict] = {}

        while True:
            records = page.get("records", [])
            for offset in range(0, len(records), _BATCH_SIZE):
                batch = records[offset:offset + _BATCH_SIZE]
                contact_to_account = {
                    str(row.get("Id")): str(row.get("AccountId"))
                    for row in batch if row.get("Id") and row.get("AccountId")
                }
                ids = list(contact_to_account)
                activity = await _activity_for_batch(client, ids, since)
                engaged = activity["email"] | activity["calls"] | activity["tasks"]
                global_email.update(activity["email"])
                global_calls.update(activity["calls"])
                global_tasks.update(activity["tasks"])
                global_engaged.update(engaged)

                for contact_id, account_id in contact_to_account.items():
                    stats = account_stats.setdefault(account_id, {
                        "total_contacts": 0,
                        "engaged_ids": set(),
                    })
                    stats["total_contacts"] += 1
                    if contact_id in engaged:
                        stats["engaged_ids"].add(contact_id)

                job.processed_contacts += len(batch)
                if total_contacts:
                    job.progress_percent = min(
                        99, int(job.processed_contacts * 100 / total_contacts)
                    )
                job.updated_at = _now_utc()
                db.commit()

            next_url = page.get("nextRecordsUrl")
            if not next_url:
                break
            page = await client.request("GET", next_url)

        by_account = {
            account_id: {
                "total_contacts": stats["total_contacts"],
                "engaged_contacts": len(stats["engaged_ids"]),
                "not_engaged_contacts": max(0, stats["total_contacts"] - len(stats["engaged_ids"])),
            }
            for account_id, stats in account_stats.items()
        }
        engaged_count = min(total_contacts, len(global_engaged))
        job.summary = {
            "total_contacts": total_contacts,
            "engaged": engaged_count,
            "not_engaged": max(0, total_contacts - engaged_count),
            "email_engaged": len(global_email),
            "call_engaged": len(global_calls),
            "task_engaged": len(global_tasks),
            "by_account": by_account,
        }
        job.processed_contacts = total_contacts
        job.progress_percent = 100
        job.status = "completed"
        job.error = None
        job.updated_at = _now_utc()
        db.commit()
    except Exception as exc:
        db.rollback()
        job = db.query(AudienceMetricsJob).filter_by(id=job_id, user_id=user_id).one_or_none()
        if job is not None:
            job.status = "failed"
            job.error = str(exc)[:1500]
            job.updated_at = _now_utc()
            db.commit()
    finally:
        db.close()
        _TASKS.pop(job_id, None)
