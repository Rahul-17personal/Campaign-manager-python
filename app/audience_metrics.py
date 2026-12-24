"""Asynchronous audience metrics for account discovery.

Metrics are scoped to the Salesforce user's current account search and are
calculated in batches so the discovery request does not block on the entire
Contact population.
"""
import asyncio
import time
import uuid
from datetime import datetime, timedelta, timezone

from app.db import SessionLocal
from app.models import User
from app.salesforce import SalesforceClient, soql_in

_JOBS: dict[str, dict] = {}
_TASKS: dict[str, asyncio.Task] = {}
_JOB_TTL_SECONDS = 30 * 60
_BATCH_SIZE = 500


def _cleanup() -> None:
    now = time.time()
    expired = [
        job_id for job_id, job in _JOBS.items()
        if now - job["created_at"] > _JOB_TTL_SECONDS
    ]
    for job_id in expired:
        _JOBS.pop(job_id, None)
        _TASKS.pop(job_id, None)


def get_audience_metrics_job(job_id: str, user_id: int) -> dict | None:
    _cleanup()
    job = _JOBS.get(job_id)
    if not job or job["user_id"] != user_id:
        return None
    public = {key: value for key, value in job.items() if key not in {"user_id", "created_at"}}
    return dict(public)


def start_audience_metrics_job(
    user_id: int,
    contact_soql: str,
    total_contacts: int,
    lookback_days: int,
) -> str:
    _cleanup()
    job_id = str(uuid.uuid4())
    _JOBS[job_id] = {
        "job_id": job_id,
        "user_id": user_id,
        "status": "queued" if total_contacts else "running",
        "processed_contacts": 0,
        "total_contacts": total_contacts,
        "progress_percent": 0 if total_contacts else 100,
        "summary": None,
        "error": None,
        "created_at": time.time(),
    }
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
    """Return unique Contacts with a matching Task subtype.

    This mirrors the original Next.js implementation: query Email, Call, and
    other Task subtypes separately, rather than filtering Task.Subject.
    """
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

    # Keep this query strategy aligned with the original Next.js app:
    #   Email: TaskSubtype = 'Email'
    #   Call:  TaskSubtype = 'Call'
    #   Other: null or a subtype other than Email/Call
    # Enhanced EmailMessage records are counted independently through their
    # EmailMessageRelation rows, exactly as in src/lib/salesforce/audience-metrics.ts.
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
    job = _JOBS[job_id]
    db = SessionLocal()
    try:
        user = db.query(User).filter_by(id=user_id).one_or_none()
        if user is None:
            raise RuntimeError("The Salesforce user for this audience metrics job no longer exists.")
        client = SalesforceClient(user, db)
        job["status"] = "running"
        since = (datetime.now(timezone.utc) - timedelta(days=lookback_days)).isoformat(timespec="milliseconds").replace("+00:00", "Z")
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

                job["processed_contacts"] += len(batch)
                if total_contacts:
                    job["progress_percent"] = min(
                        99, int(job["processed_contacts"] * 100 / total_contacts)
                    )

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
        job["summary"] = {
            "total_contacts": total_contacts,
            "engaged": engaged_count,
            "not_engaged": max(0, total_contacts - engaged_count),
            "email_engaged": len(global_email),
            "call_engaged": len(global_calls),
            "task_engaged": len(global_tasks),
            "by_account": by_account,
        }
        job["processed_contacts"] = total_contacts
        job["progress_percent"] = 100
        job["status"] = "completed"
    except Exception as exc:
        job["status"] = "failed"
        job["error"] = str(exc)[:1500]
    finally:
        db.close()
        _TASKS.pop(job_id, None)
