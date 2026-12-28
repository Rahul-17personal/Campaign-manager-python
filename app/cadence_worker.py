import asyncio
import logging
import socket
import uuid
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
import httpx
from sqlalchemy import select, update, or_, and_
from sqlalchemy.exc import IntegrityError
from app.config import settings
from app.db import SessionLocal
from app.models import (
    ActivityEvent, Campaign, CampaignAudit, CampaignCadence, CampaignContact,
    CampaignRun, EmailSendLog, User,
)
from app.salesforce import SalesforceClient
from app.eligibility import validate_contacts
from app.integrations import send_power_automate, verify_power_automate
from app.email_utils import sanitize_email_html, personalize_email_text
from app.salesforce_activities import log_outlook_email_task
from app.send_limits import local_send_date, reserve_daily_send_quota
from app.cadence_schedule import next_cadence_run_at

logger = logging.getLogger("campaign_manager.cadence")
WORKER_ID = socket.gethostname() + ":" + str(uuid.uuid4())

def utcnow():
    return datetime.now(timezone.utc)

def _as_utc(value):
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)

def recover_stale_cadences() -> int:
    now = utcnow()
    cutoff = now - timedelta(seconds=settings.cadence_recovery_seconds)
    recovered = 0
    with SessionLocal() as db:
        stale = db.query(CampaignCadence).filter(
            CampaignCadence.status == "RUNNING",
            CampaignCadence.lease_expires_at < now,
        ).all()
        for cadence in stale:
            campaign = db.get(Campaign, cadence.campaign_id)
            run = db.query(CampaignRun).filter_by(cadence_id=cadence.id, status="RUNNING").order_by(CampaignRun.started_at.desc()).first()
            changed = db.query(CampaignContact).filter_by(campaign_id=cadence.campaign_id, email_status="SENDING").all()
            for contact in changed:
                contact.email_status = "UNKNOWN"
                contact.last_error = "The worker stopped during delivery. Check Outlook Sent Items and reconcile this contact before resuming."
            pending_logs = db.query(EmailSendLog).filter(
                EmailSendLog.campaign_id == cadence.campaign_id,
                EmailSendLog.status == "SENDING",
            )
            if run:
                pending_logs = pending_logs.filter(or_(
                    EmailSendLog.campaign_run_id == run.id,
                    and_(
                        EmailSendLog.campaign_run_id.is_(None),
                        EmailSendLog.created_at >= run.started_at,
                    ),
                ))
            elif cadence.last_run_started_at:
                pending_logs = pending_logs.filter(EmailSendLog.created_at >= cadence.last_run_started_at)
            pending_logs.update({
                "status": "UNKNOWN",
                "failure_reason": "Worker lease expired while the Outlook delivery result was unknown.",
            }, synchronize_session=False)
            unknown_count = len(changed)
            if run:
                run.status = "PARTIAL"
                run.unknown_count = unknown_count
                run.error = "Worker lease expired. Potentially delivered messages were marked UNKNOWN."
                run.finished_at = now
                cadence.run_count = max(cadence.run_count, run.run_number)
            cadence.status = "PAUSED"
            cadence.next_run_at = None
            cadence.last_run_at = now
            cadence.last_run_status = "PARTIAL"
            cadence.last_run_summary = {
                "attempted_count": 0,
                "accepted_count": 0,
                "failed_count": 0,
                "skipped_count": 0,
                "unknown_count": unknown_count,
            }
            cadence.last_run_error = "Worker recovery paused this cadence. Review Outlook Sent Items and resolve UNKNOWN contacts before resuming."
            cadence.lease_owner = None
            cadence.lease_expires_at = None
            cadence.updated_at = now
            if campaign:
                campaign.status = "READY"
                db.add(CampaignAudit(
                    campaign_id=campaign.id, user_id=campaign.user_id,
                    action="CADENCE_RECOVERED_UNCERTAIN",
                    metadata_json={"cadence_id": cadence.id, "unknown_count": unknown_count},
                ))
            recovered += 1
        if recovered:
            db.commit()
    if recovered:
        logger.warning("Recovered %s stale cadence run(s) into PAUSED/UNKNOWN", recovered)
    return recovered

def claim_due_cadence(cadence_id: str, now: datetime | None = None) -> str | None:
    now = now or utcnow()
    lease_until = now + timedelta(seconds=settings.cadence_lease_seconds)
    with SessionLocal() as db:
        result = db.execute(
            update(CampaignCadence)
            .where(
                CampaignCadence.id == cadence_id,
                CampaignCadence.status == "ACTIVE",
                CampaignCadence.next_run_at.is_not(None),
                CampaignCadence.next_run_at <= now,
            )
            .values(
                status="RUNNING",
                last_run_started_at=now,
                last_run_error=None,
                lease_owner=WORKER_ID,
                lease_expires_at=lease_until,
                updated_at=now,
            )
        )
        if result.rowcount != 1:
            db.rollback()
            return None
        cadence = db.get(CampaignCadence, cadence_id)
        campaign = db.get(Campaign, cadence.campaign_id)
        if not campaign:
            db.rollback()
            return None
        run_number = cadence.run_count + 1
        run_id = str(uuid.uuid4())
        db.add(CampaignRun(
            id=run_id, campaign_id=campaign.id, cadence_id=cadence.id,
            run_number=run_number, trigger="CADENCE", status="RUNNING",
            started_at=now,
        ))
        db.add(CampaignAudit(
            campaign_id=campaign.id, user_id=campaign.user_id,
            action="CADENCE_RUN_STARTED",
            metadata_json={"cadence_id": cadence.id, "run_id": run_id, "run_number": run_number},
        ))
        db.commit()
        return run_id

def _email_config_value(config: dict, key: str, default=None):
    return config.get(key, config.get({
        "content": "html", "attachments": "attachments"
    }.get(key, key), default))

async def execute_cadence_run(cadence_id: str, run_id: str) -> dict:
    with SessionLocal() as db:
        cadence = db.get(CampaignCadence, cadence_id)
        run = db.get(CampaignRun, run_id)
        if not cadence or not run or cadence.status != "RUNNING" or cadence.lease_owner != WORKER_ID:
            return {"status": "not_claimed"}
        campaign = db.get(Campaign, cadence.campaign_id)
        user = db.get(User, campaign.user_id) if campaign else None
        if not campaign or not user:
            cadence.status = "FAILED"
            cadence.next_run_at = None
            cadence.last_run_error = "Campaign owner or campaign record is missing."
            cadence.lease_owner = None
            cadence.lease_expires_at = None
            run.status = "FAILED"
            run.error = cadence.last_run_error
            run.finished_at = utcnow()
            db.commit()
            return {"status": "failed"}

        all_contacts = list(campaign.contacts)
        # Scheduled runs also operate in bounded 50-contact batches. Later runs
        # pick up the next unprocessed audience segment.
        contacts = [contact for contact in all_contacts
                    if contact.email_status not in {"ACCEPTED", "UNKNOWN", "SENDING", "SKIPPED"}]
        # Process untouched audience members before retrying prior failures.
        contacts.sort(key=lambda contact: contact.email_status == "FAILED")
        contacts = contacts[:settings.max_campaign_contacts]
        email_config = cadence.email_config or {}
        subject_template = str(_email_config_value(email_config, "subject", "") or "")
        html_template = str(_email_config_value(email_config, "html", "") or "")
        cc = _email_config_value(email_config, "cc", []) or []
        bcc = _email_config_value(email_config, "bcc", []) or []
        attachments = _email_config_value(email_config, "attachments", []) or []
        attachment_payload = []
        for item in attachments:
            if not isinstance(item, dict) or not item.get("name") or not item.get("contentBytes"):
                raise RuntimeError("Stored cadence attachment configuration is invalid.")
            attachment_payload.append({"Name": item["name"], "ContentBytes": item["contentBytes"]})

        if campaign.channel != "EMAIL" or not all_contacts or len(all_contacts) > settings.max_campaign_audience_contacts:
            raise RuntimeError("A cadence requires an email campaign within the configured audience capacity.")
        if any(contact.email_status in {"UNKNOWN", "SENDING"} for contact in all_contacts):
            raise RuntimeError("This campaign contains UNKNOWN/SENDING email outcomes. Reconcile delivery from Outlook Sent Items before resuming its cadence.")

        if not contacts:
            cadence.status = "COMPLETED"
            cadence.next_run_at = None
            cadence.last_run_at = utcnow()
            cadence.last_run_status = "COMPLETED"
            cadence.lease_owner = None
            cadence.lease_expires_at = None
            run.status = "COMPLETED"
            run.finished_at = utcnow()
            db.commit()
            return {"status": "completed", "accepted_count": 0}

        flow_identity = await verify_power_automate()
        sf = SalesforceClient(user, db)
        eligible, excluded = await validate_contacts(
            sf, [contact.salesforce_contact_id for contact in contacts], "EMAIL", campaign.lookback_days,
        )
        eligible_by_id = {item["salesforce_contact_id"]: item for item in eligible}
        excluded_by_id = {item["id"]: item for item in excluded}
        skipped_count = len(excluded)
        for contact in contacts:
            exclusion = excluded_by_id.get(contact.salesforce_contact_id)
            if exclusion:
                contact.email_status = "SKIPPED"
                contact.last_error = " ".join(exclusion.get("reasons", []))[:1000]
        db.commit()

        accepted_count = 0
        failed_count = 0
        unknown_count = 0
        attempted_count = 0
        quota_date = local_send_date()[0]

        for saved in contacts:
            current = eligible_by_id.get(saved.salesforce_contact_id)
            if not current:
                continue

            # Extend the worker lease while a large batch is being delivered.
            cadence.lease_expires_at = utcnow() + timedelta(seconds=settings.cadence_lease_seconds)
            db.commit()

            reserved, remaining, reserved_date = reserve_daily_send_quota(db, user.id)
            if not reserved:
                run.error = "The user's daily Outlook send limit was reached. Remaining recipients stay unsent for the next scheduled run."
                break

            attempt_key = f"{run.id}:{saved.salesforce_contact_id}"
            existing_log = db.query(EmailSendLog).filter_by(attempt_key=attempt_key).one_or_none()
            if existing_log:
                if existing_log.status in {"ACCEPTED", "UNKNOWN", "SENDING"}:
                    if existing_log.status in {"UNKNOWN", "SENDING"}:
                        saved.email_status = "UNKNOWN"
                        saved.last_error = "An earlier attempt has an uncertain result. Check Outlook Sent Items before retrying."
                        unknown_count += 1
                    continue
            else:
                existing_log = EmailSendLog(
                    attempt_key=attempt_key, user_id=user.id, campaign_id=campaign.id,
                    campaign_run_id=run.id, salesforce_contact_id=saved.salesforce_contact_id,
                    local_date=reserved_date, timezone=settings.app_timezone, status="SENDING",
                )
                db.add(existing_log)
            saved.email_status = "SENDING"
            saved.last_error = None
            attempted_count += 1
            db.commit()

            contact_context = {
                "first_name": current.get("first_name"),
                "last_name": current.get("last_name"),
                "email": current.get("email"),
                "account_name": current.get("account_name"),
                "account_industry": current.get("account_industry"),
                "salesforce_contact_id": saved.salesforce_contact_id,
                "salesforce_account_id": current.get("salesforce_account_id"),
            }
            sender_name = flow_identity["display_name"]
            personalized_subject = personalize_email_text(subject_template, contact_context, campaign.name, sender_name)
            personalized_html = sanitize_email_html(personalize_email_text(html_template, contact_context, campaign.name, sender_name))
            payload = {
                "action": "send",
                "to": current.get("email"),
                "subject": personalized_subject,
                "html": personalized_html,
                "cc": cc,
                "bcc": bcc,
                "attachments": attachment_payload,
            }
            try:
                sent = await send_power_automate(payload)
                if sent.get("accepted") is not True:
                    raise RuntimeError(sent.get("error") or sent.get("message") or "Power Automate did not confirm Outlook acceptance.")
                sent_at = utcnow()
                saved.email_status = "ACCEPTED"
                saved.email_sent_at = sent_at
                saved.email = current.get("email")
                saved.last_error = None
                existing_log.status = "ACCEPTED"
                existing_log.provider_message_id = str(sent.get("messageId") or "")[:255] or None
                existing_log.sent_at = sent_at
                activity_id = f"cadence:{run.id}:{saved.salesforce_contact_id}"
                activity = db.query(ActivityEvent).filter_by(provider="OUTLOOK", external_id=activity_id).one_or_none()
                if activity is None:
                    activity = ActivityEvent(
                        user_id=user.id, campaign_id=campaign.id, provider="OUTLOOK",
                        external_id=activity_id, contact_email=current.get("email"),
                        salesforce_contact_id=saved.salesforce_contact_id, event_type="email_sent",
                        event_at=sent_at, payload={"subject": personalized_subject, "sender": flow_identity["sender_email"], "cadence_run_id": run.id},
                        sync_status="PENDING",
                    )
                    db.add(activity)
                try:
                    task_id, _ = await log_outlook_email_task(
                        sf, campaign, contact_context, personalized_subject,
                        flow_identity["sender_email"], sent_at.isoformat(), activity_key=activity_id,
                    )
                    activity.salesforce_task_id = task_id
                    activity.sync_status = "SYNCED"
                except Exception as sync_error:
                    activity.sync_status = "FAILED"
                    activity.payload = {**activity.payload, "_sync_error": str(sync_error)[:1000]}
                accepted_count += 1
                db.commit()
            except Exception as exc:
                status_code = getattr(getattr(exc, "response", None), "status_code", None)
                ambiguous = isinstance(exc, (httpx.TimeoutException, httpx.TransportError)) or status_code is None or status_code >= 500
                delivery_status = "UNKNOWN" if ambiguous else "FAILED"
                saved.email_status = delivery_status
                saved.last_error = str(exc)[:1000]
                existing_log.status = delivery_status
                existing_log.failure_reason = str(exc)[:1000]
                if ambiguous:
                    unknown_count += 1
                else:
                    failed_count += 1
                db.commit()

        finished = utcnow()
        next_run_count = cadence.run_count + 1
        paused_uncertain = unknown_count > 0
        remaining_pending = any(
            contact.email_status not in {"ACCEPTED", "UNKNOWN", "SENDING", "SKIPPED"}
            for contact in campaign.contacts
        )
        if paused_uncertain:
            next_status = "PAUSED"
            next_run_at = None
            cadence.last_run_error = "At least one email has uncertain delivery. Check Outlook Sent Items and reconcile UNKNOWN contacts before resuming."
        elif not remaining_pending or next_run_count >= cadence.max_runs:
            next_status = "COMPLETED"
            next_run_at = None
            cadence.last_run_error = run.error
        else:
            next_status = "ACTIVE"
            next_run_at = next_cadence_run_at(
                cadence.frequency, cadence.interval, cadence.days_of_week or [],
                cadence.send_time, cadence.time_zone, cadence.start_date, after=finished,
            )
            cadence.last_run_error = run.error

        cadence.status = next_status
        cadence.run_count = next_run_count
        cadence.next_run_at = next_run_at
        cadence.last_run_at = finished
        cadence.last_run_status = "PARTIAL" if failed_count or unknown_count or run.error else "COMPLETED"
        cadence.last_run_summary = {
            "attempted_count": attempted_count,
            "accepted_count": accepted_count,
            "failed_count": failed_count,
            "skipped_count": skipped_count,
            "unknown_count": unknown_count,
        }
        cadence.lease_owner = None
        cadence.lease_expires_at = None
        cadence.updated_at = finished
        run.status = cadence.last_run_status
        run.attempted_count = attempted_count
        run.accepted_count = accepted_count
        run.failed_count = failed_count
        run.skipped_count = skipped_count
        run.unknown_count = unknown_count
        run.error = run.error or cadence.last_run_error
        run.finished_at = finished
        campaign.status = "COMPLETED" if next_status == "COMPLETED" else "READY"
        db.add(CampaignAudit(
            campaign_id=campaign.id, user_id=user.id, action="CADENCE_RUN_FINISHED",
            metadata_json={"cadence_id": cadence.id, "run_id": run.id, "status": run.status,
                           "accepted": accepted_count, "failed": failed_count, "skipped": skipped_count,
                           "unknown": unknown_count},
        ))
        db.commit()
        return {"status": next_status, "accepted": accepted_count, "failed": failed_count, "unknown": unknown_count}

async def run_cadence(cadence_id: str, run_id: str) -> dict:
    try:
        return await execute_cadence_run(cadence_id, run_id)
    except Exception as exc:
        logger.exception("Cadence execution failed for %s", cadence_id)
        with SessionLocal() as db:
            cadence = db.get(CampaignCadence, cadence_id)
            run = db.get(CampaignRun, run_id)
            if cadence and cadence.lease_owner == WORKER_ID:
                now = utcnow()
                for contact in db.query(CampaignContact).filter_by(campaign_id=cadence.campaign_id, email_status="SENDING").all():
                    contact.email_status = "UNKNOWN"
                    contact.last_error = "Cadence stopped during delivery; check Outlook Sent Items before resuming."
                db.query(EmailSendLog).filter_by(campaign_run_id=run_id, status="SENDING").update(
                    {"status": "UNKNOWN", "failure_reason": str(exc)[:1000]}, synchronize_session=False,
                )
                cadence.status = "PAUSED"
                cadence.next_run_at = None
                cadence.last_run_at = now
                cadence.last_run_status = "PARTIAL"
                cadence.last_run_error = "Cadence run was interrupted and paused: " + str(exc)[:900]
                cadence.last_run_summary = {"attempted_count": run.attempted_count if run else 0,
                    "accepted_count": run.accepted_count if run else 0, "failed_count": run.failed_count if run else 0,
                    "skipped_count": run.skipped_count if run else 0, "unknown_count": 1}
                cadence.lease_owner = None
                cadence.lease_expires_at = None
                if run:
                    run.status = "PARTIAL"
                    run.error = str(exc)[:1000]
                    run.finished_at = now
                    run.unknown_count = max(run.unknown_count, 1)
                db.commit()
        return {"status": "paused_unknown"}

async def cadence_tick():
    recover_stale_cadences()
    now = utcnow()
    with SessionLocal() as db:
        due_ids = [
            item[0] for item in db.execute(
                select(CampaignCadence.id).where(
                    CampaignCadence.status == "ACTIVE",
                    CampaignCadence.next_run_at.is_not(None),
                    CampaignCadence.next_run_at <= now,
                ).limit(100)
            ).all()
        ]
    for cadence_id in due_ids:
        run_id = claim_due_cadence(cadence_id, now)
        if run_id:
            await run_cadence(cadence_id, run_id)

async def serve_worker():
    from apscheduler.schedulers.asyncio import AsyncIOScheduler
    from apscheduler.triggers.interval import IntervalTrigger
    scheduler = AsyncIOScheduler(timezone="UTC")
    scheduler.add_job(
        cadence_tick,
        IntervalTrigger(seconds=max(5, settings.worker_poll_seconds)),
        id="campaign-cadence-poll",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    scheduler.start()
    logger.info("Campaign cadence worker started; polling every %s seconds", settings.worker_poll_seconds)
    await cadence_tick()
    try:
        while True:
            await asyncio.sleep(3600)
    finally:
        scheduler.shutdown(wait=False)
