import base64
import hashlib
import hmac
import json
import re
import secrets
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Query
from fastapi.responses import RedirectResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field, field_validator
from typing import Literal
from sqlalchemy.orm import Session
from app.config import settings
from app.db import get_db
from app.models import User, Campaign, CampaignContact, ActivityEvent, EmailSendLog
from app.security import current_user, encrypt_token, decrypt_token
from app.salesforce import make_pkce, authorization_url, exchange_code, login_user, SalesforceClient, valid_field, soql_literal, soql_in
from app.eligibility import validate_contacts
from app.engagement import calculate_engagement
from app.integrations import send_power_automate, verify_power_automate, ReplyClient
from app.email_utils import sanitize_email_html, personalize_email_text
from app.salesforce_activities import log_outlook_email_task
from app.ai import parse_campaign_prompt, generate_campaign_email_draft
from app.reply_sync import ingest_reply_activity, stable_event_hash
from app.send_limits import reserve_daily_send_quota, local_send_date
from app.cadence_schedule import next_cadence_run_at
from app.models import CampaignCadence, CampaignRun, CampaignAudit
from app.audience_metrics import start_audience_metrics_job, get_audience_metrics_job

router = APIRouter()

def require_user(request: Request, db: Session) -> User:
    user = current_user(request, db)
    if not user:
        raise HTTPException(401, "Sign in with Salesforce to continue.")
    return user

class CampaignCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    channel: str = "EMAIL"
    contact_ids: list[str] = Field(min_length=1, max_length=50)
    filters: dict = Field(default_factory=dict)
    lookback_days: int = Field(default=90, ge=1, le=3650)
    salesforce_fields: dict = Field(default_factory=dict)

class CampaignUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=255)
    lookback_days: int | None = Field(default=None, ge=1, le=3650)
    filters: dict | None = None
    salesforce_fields: dict | None = None
    contact_ids: list[str] | None = Field(default=None, min_length=1, max_length=50)
    status: Literal["DRAFT", "READY", "ARCHIVED"] | None = None

class CampaignAddContacts(BaseModel):
    contact_ids: list[str] = Field(min_length=1, max_length=50)
    lookback_days: int = Field(default=90, ge=1, le=3650)
    filters: dict = Field(default_factory=dict)

class CadenceCreate(BaseModel):
    frequency: Literal["DAILY", "WEEKLY"]
    interval: int = Field(ge=1, le=30)
    days_of_week: list[int] = Field(default_factory=list, max_length=7)
    send_time: str = Field(min_length=5, max_length=5)
    time_zone: str = Field(min_length=1, max_length=100)
    start_date: str = Field(min_length=10, max_length=10)
    max_runs: int = Field(ge=1, le=30)
    subject: str = Field(min_length=1, max_length=255)
    html: str = Field(min_length=1, max_length=50000)
    cc: list[str] = Field(default_factory=list, max_length=10)
    bcc: list[str] = Field(default_factory=list, max_length=10)
    attachments: list["EmailAttachment"] = Field(default_factory=list, max_length=8)

    @field_validator("send_time")
    @classmethod
    def validate_send_time(cls, value):
        if len(value) != 5 or value[2] != ":" or not value[:2].isdigit() or not value[3:].isdigit():
            raise ValueError("Send time must use 24-hour HH:MM format.")
        hour, minute = int(value[:2]), int(value[3:])
        if hour > 23 or minute > 59:
            raise ValueError("Send time must use 24-hour HH:MM format.")
        return value

    @field_validator("start_date")
    @classmethod
    def validate_start_date(cls, value):
        try:
            parsed = datetime.strptime(value, "%Y-%m-%d").date()
        except ValueError as exc:
            raise ValueError("Start date must use YYYY-MM-DD.") from exc
        if parsed.isoformat() != value:
            raise ValueError("Start date must use YYYY-MM-DD.")
        return value

    @field_validator("days_of_week")
    @classmethod
    def validate_days(cls, values):
        if len(set(values)) != len(values) or any(day < 0 or day > 6 for day in values):
            raise ValueError("Weekdays must be unique values from 0 (Sunday) through 6 (Saturday).")
        return values

    @field_validator("cc", "bcc")
    @classmethod
    def validate_recipients(cls, values):
        cleaned = []
        for value in values:
            candidate = value.strip()
            local, separator, domain = candidate.partition("@")
            if not separator or not local or not domain or any(ch.isspace() for ch in candidate) or "." not in domain:
                raise ValueError("CC and BCC entries must be valid email addresses.")
            cleaned.append(candidate)
        return cleaned

class CadenceAction(BaseModel):
    action: Literal["pause", "resume", "cancel"]

class DeliveryReconcile(BaseModel):
    outcome: Literal["ACCEPTED", "NOT_SENT"]
    note: str = Field(default="", max_length=500)

class EmailAttachment(BaseModel):
    name: str = Field(min_length=1, max_length=180)
    contentType: str = Field(min_length=1, max_length=120)
    contentBytes: str = Field(min_length=4, max_length=4200000)

CadenceCreate.model_rebuild()

class EmailSend(BaseModel):
    subject: str = Field(min_length=1, max_length=255)
    html: str = Field(min_length=1, max_length=50000)
    cc: list[str] = Field(default_factory=list, max_length=10)
    bcc: list[str] = Field(default_factory=list, max_length=10)
    attachments: list[EmailAttachment] = Field(default_factory=list, max_length=8)

    @field_validator("cc", "bcc")
    @classmethod
    def validate_addresses(cls, values):
        cleaned = []
        for value in values:
            candidate = value.strip()
            local, separator, domain = candidate.partition("@")
            if (
                not separator
                or not local
                or not domain
                or any(character.isspace() for character in candidate)
                or "." not in domain
                or domain.startswith(".")
                or domain.endswith(".")
            ):
                raise ValueError("CC and BCC entries must be valid email addresses.")
            cleaned.append(candidate)
        return cleaned

@router.get("/auth/salesforce/login")
async def salesforce_login(request: Request):
    if not settings.salesforce_client_id:
        raise HTTPException(503, "Set SALESFORCE_CLIENT_ID in .env first.")
    verifier, challenge = make_pkce()
    state = secrets.token_urlsafe(32)
    request.session["sf_oauth_state"] = state
    request.session["sf_pkce_verifier_enc"] = encrypt_token(verifier)
    return RedirectResponse(authorization_url(state, challenge))

@router.get("/auth/salesforce/callback")
async def salesforce_callback(request: Request, code: str | None = None, state: str | None = None, error: str | None = None, db: Session = Depends(get_db)):
    if error:
        raise HTTPException(400, "Salesforce authorization was not completed: " + error)
    expected = request.session.pop("sf_oauth_state", None)
    verifier = decrypt_token(request.session.pop("sf_pkce_verifier_enc", None))
    if not expected or not state or not secrets.compare_digest(expected,state) or not verifier or not code:
        raise HTTPException(400, "Invalid or expired Salesforce OAuth state. Try signing in again.")
    user = await login_user(db, await exchange_code(code, verifier))
    request.session.clear()
    request.session["user_id"] = user.id
    return RedirectResponse("/", status_code=303)

@router.post("/auth/logout")
async def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/", status_code=303)

@router.get("/api/me")
async def me(request: Request, db: Session = Depends(get_db)):
    user = current_user(request,db)
    if not user: return {"authenticated":False}
    return {"authenticated":True,"name":user.display_name or user.username,"salesforce_user_id":user.salesforce_user_id}

class PromptParseRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=8000)

@router.post("/api/campaigns/parse")
async def parse_campaign_filters(body: PromptParseRequest, request: Request, db: Session = Depends(get_db)):
    require_user(request, db)
    try:
        return await parse_campaign_prompt(body.prompt)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    except RuntimeError as exc:
        raise HTTPException(503, str(exc))
    except Exception as exc:
        raise HTTPException(502, "Campaign prompt parsing failed: " + str(exc))
@router.get("/api/accounts/overview")
async def accounts_overview(
    request: Request,
    industry: str = "",
    industry_group: str = "",
    team: str = "",
    campaign_type: str = "",
    country: str = "",
    state: str = "",
    time_zone: str = "",
    hq_region: str = "",
    sort_by: str = "name",
    sort_order: str = "ASC",
    limit: int = Query(100, ge=1, le=200),
    next_records_url: str = "",
    metrics_job_id: str = "",
    lookback_days: int = Query(90, ge=1, le=3650),
    db: Session = Depends(get_db),
):
    user = require_user(request, db)
    sf = SalesforceClient(user, db)
    described = await sf.describe("Account")
    readable = {item["name"] for item in described.get("fields", [])}
    mapping = {
        "industry": settings.sf_account_industry_field,
        "industry_group": settings.sf_account_industry_group_field,
        "team": settings.sf_account_team_field,
        "campaign_type": settings.sf_account_campaign_type_field,
        "country": settings.sf_account_country_field,
        "state": settings.sf_account_state_field,
        "time_zone": settings.sf_account_time_zone_field,
        "hq_region": settings.sf_account_hq_region_field,
    }
    filters = [
        (industry, mapping["industry"]), (industry_group, mapping["industry_group"]),
        (team, mapping["team"]), (campaign_type, mapping["campaign_type"]),
        (country, mapping["country"]), (state, mapping["state"]),
        (time_zone, mapping["time_zone"]), (hq_region, mapping["hq_region"]),
    ]
    clauses = []
    for value, field_name in filters:
        if not value.strip():
            continue
        if not field_name:
            raise HTTPException(422, "The filter is not configured. Set the corresponding SF_ACCOUNT_*_FIELD value in .env.")
        field_name = valid_field(field_name)
        if field_name not in readable:
            raise HTTPException(422, f"Salesforce field {field_name} is not readable by this user.")
        values = list(dict.fromkeys(part.strip() for part in value.split(",") if part.strip()))
        if len(values) == 1:
            clauses.append(field_name + " = " + soql_literal(values[0]))
        elif values:
            clauses.append(field_name + " IN (" + ",".join(soql_literal(item) for item in values) + ")")

    sort_key = sort_by.strip().lower()
    sort_field = "Name" if sort_key == "name" else mapping.get(sort_key)
    if not sort_field:
        raise HTTPException(422, "Unsupported account sort field.")
    sort_field = valid_field(sort_field)
    if sort_field not in readable:
        raise HTTPException(422, f"Salesforce field {sort_field} is not readable by this user.")
    direction = sort_order.strip().upper()
    if direction not in {"ASC", "DESC"}:
        raise HTTPException(422, "Sort order must be ASC or DESC.")

    cursor_data = None
    if next_records_url:
        if not next_records_url.startswith("cmcursor:"):
            raise HTTPException(400, "Invalid Account continuation cursor. Run Find accounts again.")
        try:
            import base64
            token = next_records_url.removeprefix("cmcursor:")
            raw = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4))
            cursor_data = json.loads(raw.decode("utf-8"))
            after_name = cursor_data.get("after_name")
            after_id = cursor_data.get("after_id")
            if not isinstance(after_name, str) or len(after_name) > 255:
                raise ValueError("Invalid Account name cursor.")
            if not isinstance(after_id, str) or not re.fullmatch(r"[A-Za-z0-9]{15}(?:[A-Za-z0-9]{3})?", after_id):
                raise ValueError("Invalid Account ID cursor.")
            cursor_total = int(cursor_data.get("total_size"))
            metrics_job_id = str(cursor_data.get("metrics_job_id") or "")
            if not re.fullmatch(r"[0-9a-f-]{36}", metrics_job_id, re.IGNORECASE):
                raise ValueError("Invalid engagement metrics cursor.")
        except Exception as exc:
            raise HTTPException(400, "Invalid Account continuation cursor. Run Find accounts again.") from exc

    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    page_clauses = list(clauses)
    if cursor_data:
        page_clauses.append(
            "(Name > " + soql_literal(after_name)
            + " OR (Name = " + soql_literal(after_name)
            + " AND Id > " + soql_literal(after_id) + "))"
        )
    page_where = " WHERE " + " AND ".join(page_clauses) if page_clauses else ""
    select_fields = ["Id"] + (["Name"] if "Name" in readable else [])
    for field_name in mapping.values():
        if field_name and field_name in readable and field_name not in select_fields:
            select_fields.append(field_name)
    soql = "SELECT " + ", ".join(select_fields) + " FROM Account" + page_where
    soql += " ORDER BY Name ASC, Id ASC LIMIT " + str(limit + 1)
    try:
        result = await sf.query(soql)
    except Exception as exc:
        raise HTTPException(502, "Salesforce account query failed: " + str(exc))

    if cursor_data:
        total_size = cursor_total
        metrics = get_audience_metrics_job(metrics_job_id, user.id)
        if metrics is None:
            raise HTTPException(410, "The Account engagement calculation expired. Run Find accounts again.")
    else:
        try:
            total_result = await sf.query(
                "SELECT COUNT(Id) totalAccounts FROM Account" + where
            )
            total_size = int(total_result.get("records", [{}])[0].get("totalAccounts") or 0)
            contact_soql = (
                "SELECT Id, AccountId FROM Contact WHERE AccountId IN "
                "(SELECT Id FROM Account" + where + ") ORDER BY Id"
            )
            count_result = await sf.query(
                "SELECT COUNT(Id) totalContacts FROM Contact WHERE AccountId IN "
                "(SELECT Id FROM Account" + where + ")"
            )
            total_contact_count = int(count_result.get("records", [{}])[0].get("totalContacts") or 0)
            metrics_job_id = start_audience_metrics_job(
                user.id, contact_soql, total_contact_count, lookback_days
            )
            metrics = get_audience_metrics_job(metrics_job_id, user.id)
        except Exception as exc:
            raise HTTPException(502, "The full-audience account/engagement calculation could not be started: " + str(exc))

    fetched_rows = result.get("records", [])
    has_more = len(fetched_rows) > limit
    salesforce_rows = fetched_rows[:limit]
    by_account = ((metrics or {}).get("summary") or {}).get("by_account", {})
    records = []
    for row in salesforce_rows:
        account_id = row.get("Id")
        account_metric = by_account.get(account_id, {})
        records.append({
            "id": account_id,
            "name": row.get("Name"),
            "industry": row.get(mapping["industry"]) if mapping["industry"] else None,
            "industry_group": row.get(mapping["industry_group"]) if mapping["industry_group"] else None,
            "team": row.get(mapping["team"]) if mapping["team"] else None,
            "campaign_type": row.get(mapping["campaign_type"]) if mapping["campaign_type"] else None,
            "country": row.get(mapping["country"]) if mapping["country"] else None,
            "state": row.get(mapping["state"]) if mapping["state"] else None,
            "time_zone": row.get(mapping["time_zone"]) if mapping["time_zone"] else None,
            "hq_region": row.get(mapping["hq_region"]) if mapping["hq_region"] else None,
            "contact_count": account_metric.get("total_contacts"),
            "engaged_contact_count": account_metric.get("engaged_contacts"),
            "not_engaged_contact_count": account_metric.get("not_engaged_contacts"),
        })

    next_cursor = None
    if has_more and salesforce_rows:
        last = salesforce_rows[-1]
        payload = {
            "after_name": str(last.get("Name") or ""),
            "after_id": str(last.get("Id") or ""),
            "total_size": total_size,
            "metrics_job_id": metrics_job_id,
        }
        import base64
        encoded = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode()).decode().rstrip("=")
        next_cursor = "cmcursor:" + encoded

    return {
        "total_size": total_size,
        "records": records,
        "next_records_url": next_cursor,
        "sort_by": sort_key,
        "sort_order": direction,
        "metrics_job_id": metrics_job_id,
        "metrics_status": (metrics or {}).get("status", "running"),
        "metrics_processed": (metrics or {}).get("processed_contacts", 0),
        "metrics_total": (metrics or {}).get("total_contacts", 0),
        "metrics_summary": (metrics or {}).get("summary"),
        "metrics_error": (metrics or {}).get("error"),
    }


@router.get("/api/accounts/metrics")
async def account_metrics(request: Request, job_id: str = Query(min_length=36, max_length=36), db: Session = Depends(get_db)):
    user = require_user(request, db)
    result = get_audience_metrics_job(job_id, user.id)
    if result is None:
        raise HTTPException(404, "Account engagement calculation was not found or has expired.")
    return result


@router.get("/api/accounts/filter-options")
async def account_filter_options(request: Request, country: list[str] = Query(default=[]), db: Session = Depends(get_db)):
    user = require_user(request, db)
    sf = SalesforceClient(user, db)
    described = await sf.describe("Account")
    fields = {item["name"]: item for item in described.get("fields", [])}
    result = {
        "industries": [], "industry_groups": [], "teams": [], "campaign_types": [],
        "countries": [], "states": [], "time_zones": [], "hq_regions": [],
    }
    for option_key, field_name in [
        ("industries", settings.sf_account_industry_field),
        ("industry_groups", settings.sf_account_industry_group_field),
    ]:
        if field_name and field_name in fields:
            result[option_key] = [
                option["value"] for option in fields[field_name].get("picklistValues", [])
                if option.get("active")
            ]
    mapping = {
        "teams": settings.sf_account_team_field,
        "campaign_types": settings.sf_account_campaign_type_field,
        "countries": settings.sf_account_country_field,
        "states": settings.sf_account_state_field,
        "time_zones": settings.sf_account_time_zone_field,
        "hq_regions": settings.sf_account_hq_region_field,
    }
    selected_countries = list(dict.fromkeys(
        item.strip() for value in country for item in value.split(",") if item.strip()
    ))
    country_constraint = ""
    country_field_name = mapping["countries"]
    if selected_countries and country_field_name and country_field_name in fields:
        country_field = valid_field(country_field_name)
        country_constraint = " AND " + country_field + " IN (" + ",".join(
            soql_literal(item) for item in selected_countries
        ) + ")"
    for option_key, field_name in mapping.items():
        if not field_name or field_name not in fields:
            continue
        try:
            api_name = valid_field(field_name)
            restrict_by_country = option_key in {"states", "time_zones", "hq_regions"} and country_constraint
            clause = " WHERE " + api_name + " != null" + (country_constraint if restrict_by_country else "")
            soql = "SELECT " + api_name + " FROM Account" + clause + " GROUP BY " + api_name + " ORDER BY " + api_name + " LIMIT 500"
            rows = await sf.query_all(soql, 500)
            result[option_key] = [str(row[api_name]) for row in rows if row.get(api_name) not in (None, "")]
        except Exception:
            result[option_key] = []
    return result

CONTACT_SEARCH_CURSOR_PREFIX = "cmcontacts:"


def _encode_contact_search_cursor(user_id: int, payload: dict) -> str:
    encoded = base64.urlsafe_b64encode(
        json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    ).decode("ascii").rstrip("=")
    signed_value = f"{user_id}:{encoded}".encode("utf-8")
    signature = hmac.new(settings.session_secret.encode("utf-8"), signed_value, hashlib.sha256).hexdigest()
    return CONTACT_SEARCH_CURSOR_PREFIX + encoded + "." + signature


def _decode_contact_search_cursor(token: str, user_id: int) -> dict:
    try:
        encoded, supplied_signature = token.removeprefix(CONTACT_SEARCH_CURSOR_PREFIX).split(".", 1)
        signed_value = f"{user_id}:{encoded}".encode("utf-8")
        expected_signature = hmac.new(
            settings.session_secret.encode("utf-8"), signed_value, hashlib.sha256
        ).hexdigest()
        if not secrets.compare_digest(expected_signature, supplied_signature):
            raise ValueError("Invalid signature.")
        raw = base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4))
        payload = json.loads(raw.decode("utf-8"))
        if not isinstance(payload, dict) or str(payload.get("user_id")) != str(user_id):
            raise ValueError("Invalid cursor owner.")
        expires_at = int(payload.get("expires_at", 0))
        if expires_at < int(datetime.now(timezone.utc).timestamp()):
            raise HTTPException(410, "Contact search expired. Click Next again to start a fresh search.")
        account_ids = payload.get("account_ids", [])
        if (
            not isinstance(account_ids, list)
            or len(account_ids) > 50
            or any(not isinstance(item, str) or not re.fullmatch(r"[A-Za-z0-9]{15}(?:[A-Za-z0-9]{3})?", item) for item in account_ids)
        ):
            raise ValueError("Invalid Account scope.")
        if not isinstance(payload.get("search", ""), str) or len(payload.get("search", "")) > 255:
            raise ValueError("Invalid search.")
        if not isinstance(payload.get("after_name"), str) or len(payload["after_name"]) > 255:
            raise ValueError("Invalid Contact name cursor.")
        if not isinstance(payload.get("after_id"), str) or not re.fullmatch(r"[A-Za-z0-9]{15}(?:[A-Za-z0-9]{3})?", payload["after_id"]):
            raise ValueError("Invalid Contact ID cursor.")
        if not isinstance(payload.get("total_size"), int) or payload["total_size"] < 0:
            raise ValueError("Invalid Contact total.")
        if not isinstance(payload.get("lookback_days"), int) or not 1 <= payload["lookback_days"] <= 3650:
            raise ValueError("Invalid engagement lookback.")
        return payload
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(400, "Invalid Contact continuation cursor. Run the Contact search again.") from exc


@router.get("/api/contacts/search")
async def contacts_search(
    request: Request,
    account_ids: str = "",
    account_id: str = "",
    search: str = "",
    lookback_days: int = Query(90, ge=1, le=3650),
    limit: int = Query(100, ge=1, le=200),
    next_records_url: str = "",
    db: Session = Depends(get_db),
):
    user = require_user(request, db)
    sf = SalesforceClient(user, db)
    cursor_payload = None
    legacy_next_url = bool(next_records_url and not next_records_url.startswith(CONTACT_SEARCH_CURSOR_PREFIX))

    if next_records_url.startswith(CONTACT_SEARCH_CURSOR_PREFIX):
        cursor_payload = _decode_contact_search_cursor(next_records_url, user.id)
        if cursor_payload["lookback_days"] != lookback_days:
            raise HTTPException(400, "The engagement lookback changed. Run the Contact search again.")
        scoped_account_ids = cursor_payload["account_ids"]
        search_term = cursor_payload["search"]
    else:
        search_term = search.strip()
        if len(search_term) > 255:
            raise HTTPException(422, "Contact search must be 255 characters or fewer.")
        scoped_account_ids = list(dict.fromkeys(
            item.strip() for item in (account_ids or account_id).split(",") if item.strip()
        ))
        if len(scoped_account_ids) > 50:
            raise HTTPException(422, "Select no more than 50 Accounts for one Contact search.")
        if any(not re.fullmatch(r"[A-Za-z0-9]{15}(?:[A-Za-z0-9]{3})?", item) for item in scoped_account_ids):
            raise HTTPException(422, "One or more Account IDs are invalid.")

    if legacy_next_url:
        expected_prefix = f"/services/data/{settings.salesforce_api_version}/query/"
        if not next_records_url.startswith(expected_prefix) or "://" in next_records_url or next_records_url.startswith("//"):
            raise HTTPException(400, "Invalid Salesforce continuation cursor.")
        try:
            result = await sf.request("GET", next_records_url)
        except Exception as exc:
            raise HTTPException(502, "Salesforce contact page failed: " + str(exc))
        rows = result.get("records", [])
        total_size = int(result.get("totalSize", len(rows)))
        response_cursor = result.get("nextRecordsUrl")
    else:
        described = await sf.describe("Contact")
        readable = {item["name"] for item in described.get("fields", [])}
        account_described = await sf.describe("Account")
        account_readable = {item["name"] for item in account_described.get("fields", [])}
        contact_map = {
            "account": "AccountId", "name": "Name", "first_name": "FirstName", "last_name": "LastName",
            "email": settings.sf_contact_email_field, "phone": settings.sf_contact_phone_field,
            "mobile_phone": settings.sf_contact_mobile_phone_field, "email_opt_out": settings.sf_contact_opt_out_field,
            "do_not_call": settings.sf_contact_do_not_call_field, "title": "Title",
        }
        if "Name" not in readable or "AccountId" not in readable:
            raise HTTPException(422, "This Salesforce user must have Contact Name and AccountId read access.")
        selected = ["Id"]
        for field_name in contact_map.values():
            field_name = valid_field(field_name)
            if field_name in readable and field_name not in selected:
                selected.append(field_name)
        account_map = {
            "name": "Name", "industry": settings.sf_account_industry_field,
            "industry_group": settings.sf_account_industry_group_field,
            "country": settings.sf_account_country_field, "state": settings.sf_account_state_field,
            "time_zone": settings.sf_account_time_zone_field, "hq_region": settings.sf_account_hq_region_field,
        }
        selected_account_fields = []
        for field_name in account_map.values():
            if not field_name:
                continue
            field_name = valid_field(field_name)
            if field_name in account_readable and field_name not in selected_account_fields:
                selected_account_fields.append(field_name)
        selected.extend("Account." + name for name in selected_account_fields)

        if scoped_account_ids:
            try:
                accessible_accounts = await sf.query(
                    "SELECT Id FROM Account WHERE Id IN " + soql_in(scoped_account_ids)
                )
            except Exception as exc:
                raise HTTPException(502, "Selected Salesforce Accounts could not be verified: " + str(exc))
            accessible_ids = {str(row.get("Id")) for row in accessible_accounts.get("records", [])}
            if accessible_ids != set(scoped_account_ids):
                raise HTTPException(
                    403,
                    "One or more selected Accounts are unavailable to your Salesforce user. Return to Account selection and refresh the list.",
                )

        clauses = []
        if scoped_account_ids:
            clauses.append("AccountId IN " + soql_in(scoped_account_ids))
        if search_term:
            needle = search_term.replace("\\", "\\\\").replace("'", "\\'")
            search_clause = "Name LIKE '%" + needle + "%'"
            email_field = valid_field(contact_map["email"])
            if email_field in readable:
                search_clause = "(" + search_clause + " OR " + email_field + " LIKE '%" + needle + "%')"
            clauses.append(search_clause)

        base_where = " WHERE " + " AND ".join(clauses) if clauses else ""
        if cursor_payload:
            after_name = soql_literal(cursor_payload["after_name"])
            after_id = soql_literal(cursor_payload["after_id"])
            clauses.append(f"(Name > {after_name} OR (Name = {after_name} AND Id > {after_id}))")
            total_size = cursor_payload["total_size"]
        else:
            try:
                count_result = await sf.query(
                    "SELECT COUNT(Id) totalContacts FROM Contact" + base_where
                )
                total_size = int(count_result.get("records", [{}])[0].get("totalContacts") or 0)
            except Exception as exc:
                raise HTTPException(502, "Salesforce Contact count failed: " + str(exc))

        page_where = " WHERE " + " AND ".join(clauses) if clauses else ""
        soql = "SELECT " + ", ".join(dict.fromkeys(selected)) + " FROM Contact" + page_where
        # Fetch one extra row to determine whether another keyset page exists.
        # Unlike a SOQL LIMIT on the entire audience, this keeps pagination available
        # for audiences larger than the first 100 Contacts.
        soql += " ORDER BY Name, Id LIMIT " + str(limit + 1)
        try:
            result = await sf.query(soql)
        except Exception as exc:
            raise HTTPException(502, "Salesforce contact query failed: " + str(exc))

        fetched_rows = result.get("records", [])
        has_more = len(fetched_rows) > limit
        rows = fetched_rows[:limit]
        response_cursor = None
        if has_more and rows:
            last_row = rows[-1]
            response_cursor = _encode_contact_search_cursor(user.id, {
                "user_id": str(user.id),
                "account_ids": scoped_account_ids,
                "search": search_term,
                "lookback_days": lookback_days,
                "total_size": total_size,
                "after_name": str(last_row.get("Name") or ""),
                "after_id": str(last_row.get("Id") or ""),
                "expires_at": int(datetime.now(timezone.utc).timestamp()) + 900,
            })

    contact_ids = [row.get("Id") for row in rows if row.get("Id")]
    try:
        engagement = await calculate_engagement(sf, contact_ids, lookback_days)
    except Exception as exc:
        raise HTTPException(502, "Recent Salesforce engagement could not be verified; contact discovery is blocked to avoid unsafe selection. " + str(exc))

    output = []
    for row in rows:
        account = row.get("Account") if isinstance(row.get("Account"), dict) else {}
        contact_id = str(row.get("Id"))
        activity = engagement.get(contact_id, {})
        output.append({
            "id": contact_id, "account_id": row.get("AccountId"),
            "name": row.get("Name"), "first_name": row.get("FirstName"), "last_name": row.get("LastName"),
            "title": row.get("Title"),
            "email": row.get(settings.sf_contact_email_field), "phone": row.get(settings.sf_contact_phone_field),
            "mobile_phone": row.get(settings.sf_contact_mobile_phone_field),
            "email_opt_out": row.get(settings.sf_contact_opt_out_field),
            "do_not_call": row.get(settings.sf_contact_do_not_call_field),
            "account_name": account.get("Name"), "account_industry": account.get(settings.sf_account_industry_field),
            "industry_group": account.get(settings.sf_account_industry_group_field),
            "country": account.get(settings.sf_account_country_field), "state": account.get(settings.sf_account_state_field),
            "time_zone": account.get(settings.sf_account_time_zone_field), "hq_region": account.get(settings.sf_account_hq_region_field),
            "email_engaged": bool(activity.get("email_engaged")), "last_email_activity_at": activity.get("last_email_at"),
            "call_engaged": bool(activity.get("call_engaged")), "last_call_activity_at": activity.get("last_call_at"),
            "task_engaged": bool(activity.get("task_engaged")), "last_task_activity_at": activity.get("last_task_at"),
            "engaged": bool(activity.get("email_engaged") or activity.get("call_engaged") or activity.get("task_engaged")),
        })
    return {
        "total_size": total_size,
        "records": output,
        "next_records_url": response_cursor,
        "lookback_days": lookback_days,
    }


@router.get("/api/campaigns/metadata")
async def campaign_metadata(request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    sf = SalesforceClient(user, db)
    try:
        describe = await sf.describe("Campaign")
        available = {item.get("name"): item for item in describe.get("fields", [])}
        labels = {
            "Type": "Campaign type",
            "Status": "Campaign status",
            "IsActive": "Active",
            "StartDate": "Start date",
            "EndDate": "End date",
            "Description": "Description",
            "ParentId": "Parent campaign",
            "CampaignMemberRecordTypeId": "Campaign member type",
            "CurrencyIsoCode": "Campaign currency",
            "BudgetedCost": "Budgeted cost",
            "ActualCost": "Actual cost",
            "ExpectedResponse": "Expected response (%)",
            "ExpectedRevenue": "Expected revenue",
            "NumberSent": "Number sent",
        }
        fields = {}
        for api_name, label in labels.items():
            field = available.get(api_name)
            fields[api_name] = {
                "label": label,
                "available": bool(field and field.get("createable")),
                "type": field.get("type") if field else None,
                "required": bool(field and field.get("createable") and field.get("nillable") is False),
                "picklist_values": [
                    {"label": item.get("label"), "value": item.get("value")}
                    for item in (field.get("picklistValues") or []) if item.get("active")
                ] if field else [],
            }
        parent_campaigns = []
        if available.get("ParentId", {}).get("createable"):
            try:
                rows = await sf.query_all("SELECT Id, Name FROM Campaign ORDER BY Name LIMIT 200", 200)
                parent_campaigns = [{"id": row["Id"], "name": row["Name"]} for row in rows if row.get("Id") and row.get("Name")]
            except Exception:
                parent_campaigns = []
        member_record_types = []
        if available.get("CampaignMemberRecordTypeId", {}).get("createable"):
            try:
                rows = await sf.query_all("SELECT Id, Name FROM RecordType WHERE SobjectType = 'CampaignMember' AND IsActive = true ORDER BY Name LIMIT 100", 100)
                member_record_types = [{"id": row["Id"], "name": row["Name"]} for row in rows if row.get("Id") and row.get("Name")]
            except Exception:
                member_record_types = []
        return {
            "object_createable": bool(describe.get("createable")),
            "campaign_owner": user.username or user.salesforce_user_id,
            "fields": fields,
            "parent_campaigns": parent_campaigns,
            "campaign_member_record_types": member_record_types,
        }
    except Exception as exc:
        raise HTTPException(502, "Salesforce Campaign metadata could not be loaded: " + str(exc))


class EligibilityCheck(BaseModel):
    contact_ids: list[str] = Field(min_length=1, max_length=50)
    channel: Literal["EMAIL", "CALL"]
    lookback_days: int = Field(default=90, ge=1, le=3650)


@router.post("/api/contacts/eligibility")
async def check_contact_eligibility(body: EligibilityCheck, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    try:
        eligible, excluded = await validate_contacts(SalesforceClient(user, db), body.contact_ids, body.channel, body.lookback_days)
    except Exception as exc:
        raise HTTPException(422, "Eligibility check failed: " + str(exc))
    return {
        "channel": body.channel,
        "selected_count": len(body.contact_ids),
        "eligible_count": len(eligible),
        "excluded_count": len(excluded),
        "eligible": eligible,
        "excluded": excluded,
    }


@router.post("/api/campaigns")
async def create_campaign(body: CampaignCreate, request: Request, db: Session = Depends(get_db)):
    user=require_user(request,db); channel=body.channel.upper()
    if channel not in {"EMAIL","CALL"}: raise HTTPException(422,"Channel must be EMAIL or CALL.")
    try: eligible,excluded=await validate_contacts(SalesforceClient(user,db),body.contact_ids,channel,body.lookback_days)
    except Exception as exc: raise HTTPException(422,str(exc))
    if excluded: return JSONResponse(status_code=409,content={"message":"Selection did not pass eligibility validation.","eligible":eligible,"excluded":excluded})
    campaign=Campaign(user_id=user.id,owner_salesforce_user_id=user.salesforce_user_id,name=body.name.strip(),channel=channel,filters=body.filters,salesforce_fields=body.salesforce_fields,lookback_days=body.lookback_days,status="READY")
    db.add(campaign); db.flush()
    for item in eligible:
        db.add(CampaignContact(campaign_id=campaign.id,salesforce_contact_id=item["salesforce_contact_id"],salesforce_account_id=item.get("salesforce_account_id"),first_name=item.get("first_name"),last_name=item.get("last_name"),email=item.get("email"),phone=item.get("phone"),mobile_phone=item.get("mobile_phone"),account_name=item.get("account_name"),account_industry=item.get("account_industry")))
    db.commit()
    return {"id":campaign.id,"name":campaign.name,"channel":campaign.channel,"status":campaign.status,"contacts":len(eligible)}

@router.get("/api/campaigns")
async def list_campaigns(
    request: Request,
    channel: str | None = Query(default=None),
    db: Session = Depends(get_db),
):
    user = require_user(request, db)
    query = db.query(Campaign).filter_by(user_id=user.id)
    if channel:
        normalized = channel.strip().upper()
        if normalized not in {"EMAIL", "CALL"}:
            raise HTTPException(422, "Channel must be EMAIL or CALL.")
        query = query.filter(Campaign.channel == normalized)
    campaigns = query.order_by(Campaign.created_at.desc()).all()
    return [{
        "id": c.id,
        "name": c.name,
        "channel": c.channel,
        "status": c.status,
        "contacts": len(c.contacts),
        "associated_accounts": len({item.salesforce_account_id for item in c.contacts if item.salesforce_account_id}),
        "created_at": c.created_at.isoformat(),
        "salesforce_campaign_id": c.salesforce_campaign_id,
        "sync_status": c.sync_status,
        "email_accepted": sum(1 for item in c.contacts if item.email_status == "ACCEPTED"),
        "email_failed": sum(1 for item in c.contacts if item.email_status == "FAILED"),
        "email_unknown": sum(1 for item in c.contacts if item.email_status in {"UNKNOWN", "SENDING"}),
        "email_ready": sum(1 for item in c.contacts if item.email_status in {"NOT_SENT", "FAILED"}),
        "call_ready": sum(1 for item in c.contacts if item.call_status in {"NOT_STARTED", "FAILED"}),
        "call_completed": sum(1 for item in c.contacts if item.call_status == "COMPLETED"),
        "call_failed": sum(1 for item in c.contacts if item.call_status == "FAILED"),
        "cadence": _cadence_dict(c.cadence),
    } for c in campaigns]


class EmailDraftRequest(BaseModel):
    prompt: str = Field(default="", max_length=4000)


@router.post("/api/campaigns/{campaign_id}/draft")
async def draft_campaign_email(campaign_id: str, body: EmailDraftRequest, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    campaign = db.query(Campaign).filter_by(id=campaign_id, user_id=user.id).one_or_none()
    if not campaign:
        raise HTTPException(404, "Campaign not found.")
    if campaign.channel != "EMAIL":
        raise HTTPException(409, "Email drafting is only available for email campaigns.")
    industries = sorted({item.account_industry for item in campaign.contacts if item.account_industry})
    try:
        return await generate_campaign_email_draft(body.prompt, campaign.name, industries)
    except Exception as exc:
        raise HTTPException(502, "Email draft generation failed: " + str(exc))


@router.post("/api/campaigns/{campaign_id}/send")
async def send_campaign(campaign_id: str, body: EmailSend, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    campaign = db.query(Campaign).filter_by(id=campaign_id, user_id=user.id).one_or_none()
    if not campaign:
        raise HTTPException(404, "Campaign not found.")
    if campaign.status == "ARCHIVED":
        raise HTTPException(409, "Restore this archived campaign before sending.")
    if campaign.cadence and campaign.cadence.status in {"ACTIVE", "RUNNING"}:
        raise HTTPException(409, "Pause or cancel the scheduled cadence before starting a manual Outlook batch.")
    if campaign.channel != "EMAIL":
        raise HTTPException(409, "Email sending is disabled for calling campaigns.")
    if not campaign.contacts:
        raise HTTPException(409, "Add at least one contact to this campaign before sending.")
    safe_html = sanitize_email_html(body.html)
    if not safe_html:
        raise HTTPException(422, "The email body is empty after removing unsupported HTML.")
    decoded_attachments = []
    total_attachment_bytes = 0
    for attachment in body.attachments:
        try:
            decoded = base64.b64decode(attachment.contentBytes, validate=True)
        except Exception:
            raise HTTPException(422, "Attachment " + attachment.name + " is not valid Base64.")
        total_attachment_bytes += len(decoded)
        decoded_attachments.append({"Name": attachment.name, "ContentBytes": attachment.contentBytes})
    if total_attachment_bytes > 2800000:
        raise HTTPException(413, "Keep combined email attachment size under 2.8 MB.")
    try:
        flow_identity = await verify_power_automate()
    except Exception as exc:
        raise HTTPException(409, "Outlook connection verification failed: " + str(exc))
    retryable = [contact for contact in campaign.contacts if contact.email_status not in {"ACCEPTED", "UNKNOWN", "SENDING", "SKIPPED"}]
    # Work through untouched recipients before revisiting earlier failures.
    retryable.sort(key=lambda contact: contact.email_status == "FAILED")
    # A campaign may contain a larger audience; each manual send operation is one batch.
    retryable = retryable[:settings.max_campaign_contacts]
    if not retryable:
        return {"accepted_count": 0, "failed_count": 0, "unknown_count": sum(1 for item in campaign.contacts if item.email_status == "UNKNOWN"), "message": "There are no unsent or retryable contacts in this campaign."}
    try:
        eligible, excluded = await validate_contacts(SalesforceClient(user, db), [item.salesforce_contact_id for item in retryable], "EMAIL", campaign.lookback_days)
    except Exception as exc:
        raise HTTPException(422, "Latest email eligibility could not be verified: " + str(exc))
    excluded_by_id = {item["id"]: item for item in excluded}
    for saved in retryable:
        if saved.salesforce_contact_id in excluded_by_id:
            saved.email_status = "SKIPPED"
            saved.last_error = " ".join(excluded_by_id[saved.salesforce_contact_id]["reasons"])[:1000]
    db.commit()
    contact_by_id = {item["salesforce_contact_id"]: item for item in eligible}
    try:
        local_now = datetime.now(ZoneInfo(settings.app_timezone))
    except Exception:
        local_now = datetime.now(timezone.utc)
    local_date = local_now.date().isoformat()
    sent_today = db.query(EmailSendLog).filter(EmailSendLog.user_id == user.id, EmailSendLog.local_date == local_date, EmailSendLog.status.in_(["ACCEPTED", "UNKNOWN", "SENDING"])).count()
    remaining_daily = max(0, settings.email_daily_limit - sent_today)
    sendable = [item for item in retryable if item.salesforce_contact_id in contact_by_id]
    if remaining_daily <= 0:
        raise HTTPException(429, "The daily personalized Outlook send limit of " + str(settings.email_daily_limit) + " has been reached for " + local_date + ".")
    if len(sendable) > remaining_daily:
        raise HTTPException(429, "Only " + str(remaining_daily) + " Outlook sends remain in the daily limit. Reduce the selected batch before sending.")
    accepted = failed = skipped = unknown = synced_to_salesforce = salesforce_sync_failed = 0
    results = []
    sf = SalesforceClient(user, db)
    for saved in sendable:
        contact = contact_by_id[saved.salesforce_contact_id]
        from sqlalchemy import update
        claimed = db.query(CampaignContact).filter(
            CampaignContact.id == saved.id,
            CampaignContact.email_status.notin_(["ACCEPTED", "UNKNOWN", "SENDING", "SKIPPED"]),
        ).update({"email_status": "SENDING", "last_error": None}, synchronize_session="fetch")
        db.commit()
        if claimed != 1:
            continue
        saved.email_status = "SENDING"
        saved.last_error = None
        reserved, remaining_after_reservation, reservation_date = reserve_daily_send_quota(db, user.id)
        if not reserved:
            saved.email_status = "NOT_SENT"
            saved.last_error = "The daily Outlook send limit was reached before this message could be submitted."
            db.commit()
            failed += 1
            results.append({"contact_id": saved.salesforce_contact_id, "email": contact["email"], "status": "NOT_SENT", "message": saved.last_error})
            continue
        send_log = EmailSendLog(
            user_id=user.id, campaign_id=campaign.id, salesforce_contact_id=saved.salesforce_contact_id,
            local_date=reservation_date, timezone=settings.app_timezone, status="SENDING",
        )
        db.add(send_log)
        db.commit()
        personalized_subject = personalize_email_text(body.subject, contact, campaign.name, flow_identity["display_name"])
        personalized_html = sanitize_email_html(personalize_email_text(safe_html, contact, campaign.name, flow_identity["display_name"]))
        payload = {"action": "send", "to": contact["email"], "subject": personalized_subject, "html": personalized_html, "cc": body.cc, "bcc": body.bcc, "attachments": decoded_attachments}
        try:
            response = await send_power_automate(payload)
            if response.get("accepted") is not True:
                raise RuntimeError(response.get("error") or response.get("message") or "Power Automate did not confirm Outlook acceptance.")
            sent_at = datetime.now(timezone.utc)
            saved.email_status = "ACCEPTED"
            saved.last_error = None
            saved.email = contact["email"]
            send_log.status = "ACCEPTED"
            send_log.provider_message_id = str(response.get("messageId") or "")[:255] or None
            send_log.sent_at = sent_at
            activity = db.query(ActivityEvent).filter_by(provider="OUTLOOK", external_id=campaign.id + ":" + saved.salesforce_contact_id).one_or_none()
            if activity is None:
                activity = ActivityEvent(user_id=user.id, campaign_id=campaign.id, provider="OUTLOOK", external_id=campaign.id + ":" + saved.salesforce_contact_id, contact_email=contact["email"], salesforce_contact_id=saved.salesforce_contact_id, event_type="email_sent", event_at=sent_at, payload={"subject": personalized_subject, "sender": flow_identity["sender_email"]}, sync_status="PENDING")
                db.add(activity)
            try:
                task_id, task_state = await log_outlook_email_task(sf, campaign, contact, personalized_subject, flow_identity["sender_email"], sent_at.isoformat())
                activity.salesforce_task_id = task_id
                activity.sync_status = "SYNCED"
                synced_to_salesforce += 1
            except Exception as sync_error:
                activity.sync_status = "FAILED"
                activity.payload = {**activity.payload, "_sync_error": str(sync_error)[:1000]}
                salesforce_sync_failed += 1
            accepted += 1
            db.commit()
            results.append({"contact_id": saved.salesforce_contact_id, "email": contact["email"], "status": "ACCEPTED", "salesforce_sync": activity.sync_status})
        except Exception as exc:
            response_obj = getattr(exc, "response", None)
            status_code = getattr(response_obj, "status_code", None)
            ambiguous = isinstance(exc, (httpx.TimeoutException, httpx.TransportError)) or status_code is None or status_code >= 500
            status = "UNKNOWN" if ambiguous else "FAILED"
            saved.email_status = status
            saved.last_error = str(exc)[:1000]
            send_log.status = status
            send_log.failure_reason = str(exc)[:1000]
            if ambiguous:
                unknown += 1
            else:
                failed += 1
            db.commit()
            results.append({"contact_id": saved.salesforce_contact_id, "email": contact["email"], "status": status, "message": str(exc)[:1000]})
    campaign.status = "COMPLETED" if all(item.email_status in {"ACCEPTED", "SKIPPED"} for item in campaign.contacts) else "READY"
    db.commit()
    return {"campaign_id": campaign.id, "sender_email": flow_identity["sender_email"], "attempted_count": len(sendable), "accepted_count": accepted, "failed_count": failed, "skipped_count": len(excluded), "unknown_count": unknown, "salesforce_tasks_created_or_reused": synced_to_salesforce, "salesforce_activity_sync_failed": salesforce_sync_failed, "remaining_daily_limit": max(0, remaining_daily - accepted - unknown), "remaining_retryable_count": sum(1 for item in campaign.contacts if item.email_status not in {"ACCEPTED", "UNKNOWN", "SENDING", "SKIPPED"}), "results": results, "message": "Outlook accepted messages are logged as Salesforce Tasks. Check Sent Items for final delivery status."}
@router.post("/api/campaigns/{campaign_id}/sync-salesforce")
async def sync_campaign(campaign_id: str, request: Request, db: Session = Depends(get_db)):
    user=require_user(request,db); campaign=db.query(Campaign).filter_by(id=campaign_id,user_id=user.id).one_or_none()
    if not campaign: raise HTTPException(404,"Campaign not found.")
    sf=SalesforceClient(user,db)
    try:
        if not campaign.salesforce_campaign_id:
            described = await sf.describe("Campaign")
            fields_by_name = {item.get("name"): item for item in described.get("fields", [])}
            supplied = campaign.salesforce_fields or {}
            values = {"Name": campaign.name}
            allowed_fields = {
                "Type", "Status", "IsActive", "StartDate", "EndDate", "Description",
                "ParentId", "CampaignMemberRecordTypeId", "CurrencyIsoCode",
                "BudgetedCost", "ActualCost", "ExpectedResponse", "ExpectedRevenue", "NumberSent",
            }
            for field_name, value in supplied.items():
                if field_name not in allowed_fields or value in (None, ""):
                    continue
                field_info = fields_by_name.get(field_name)
                if field_info and field_info.get("createable"):
                    values[field_name] = value
            owner_info = fields_by_name.get("OwnerId")
            if owner_info and owner_info.get("createable"):
                values["OwnerId"] = user.salesforce_user_id
            created = await sf.create("Campaign", values)
            campaign.salesforce_campaign_id = created["id"]
        member_rows=[{"CampaignId":campaign.salesforce_campaign_id,"ContactId":c.salesforce_contact_id,"Status":"Sent" if c.email_status=="ACCEPTED" else "Responded"} for c in campaign.contacts]
        results=await sf.composite_create("CampaignMember",member_rows)
        campaign.sync_status="COMPLETED" if all(x.get("success") for x in results) else "PARTIAL"
        db.commit()
    except Exception as exc:
        campaign.sync_status="FAILED"; db.commit()
        raise HTTPException(502,"Salesforce sync failed: "+str(exc))
    return {"salesforce_campaign_id":campaign.salesforce_campaign_id,"sync_status":campaign.sync_status,"results":results}

@router.get("/api/campaigns/{campaign_id}/orum.csv")
async def orum_export(campaign_id: str, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    campaign = db.query(Campaign).filter_by(id=campaign_id, user_id=user.id).one_or_none()
    if not campaign:
        raise HTTPException(404, "Campaign not found.")
    if campaign.channel != "CALL":
        raise HTTPException(409, "Only calling campaigns can be exported.")
    if not campaign.contacts:
        raise HTTPException(409, "Add contacts to this calling campaign before exporting to Orum.")
    call_batch = [item for item in campaign.contacts if item.call_status != "COMPLETED"]
    # Export untouched call recipients before returning failed contacts for retry.
    call_batch.sort(key=lambda item: item.call_status == "FAILED")
    call_batch = call_batch[:settings.max_campaign_contacts]
    if not call_batch:
        raise HTTPException(409, "There are no remaining contacts to export to Orum.")
    try:
        eligible, excluded = await validate_contacts(SalesforceClient(user, db), [item.salesforce_contact_id for item in call_batch], "CALL", campaign.lookback_days)
    except Exception as exc:
        raise HTTPException(422, "Latest calling eligibility could not be verified: " + str(exc))
    if excluded:
        return JSONResponse(status_code=409, content={"message": "Orum export blocked because one or more contacts are no longer eligible.", "excluded": excluded})
    import csv
    import io
    current = {item["salesforce_contact_id"]: item for item in eligible}
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["FirstName", "LastName", "Phone", "Email", "SalesforceContactId", "SalesforceAccountId", "SalesforceCampaignId", "CampaignManagerCampaignId"])
    for saved in call_batch:
        item = current[saved.salesforce_contact_id]
        writer.writerow([item.get("first_name") or "", item.get("last_name") or "", item.get("mobile_phone") or "", item.get("email") or "", saved.salesforce_contact_id, item.get("salesforce_account_id") or "", campaign.salesforce_campaign_id or "", campaign.id])
    return StreamingResponse(iter([output.getvalue()]), media_type="text/csv", headers={"Content-Disposition": "attachment; filename=" + campaign.id + "-orum.csv"})
def _report_cutoff(period: str):
    if period == "all":
        return None
    days = {"7d": 7, "30d": 30, "90d": 90}.get(period)
    if not days:
        raise HTTPException(422, "Report range must be 7d, 30d, 90d or all.")
    return datetime.now(timezone.utc) - timedelta(days=days)

async def _salesforce_campaign_performance(user: User, db: Session, cutoff):
    """Return campaigns that already exist in Salesforce, including ones not created here."""
    sf = SalesforceClient(user, db)
    try:
        describe = await sf.describe("Campaign")
        described = {item.get("name"): item for item in describe.get("fields", []) if item.get("name")}
        selected = ["Id", "Name"]
        for field_name in (
            "Type", "Status", "IsActive", "CreatedDate", "NumberOfContacts",
            "NumberOfLeads", "NumberSent", "NumberOfResponses", "OwnerId", "CreatedById",
        ):
            if field_name in described:
                selected.append(field_name)

        team_field = settings.sf_campaign_team_field.strip()
        if team_field:
            try:
                team_field = valid_field(team_field)
            except ValueError:
                team_field = ""
            if team_field not in described:
                team_field = ""
        else:
            # Prefer a readable custom field whose API name or label identifies
            # the Campaign's team, without requiring an env setting in common orgs.
            team_candidates = [
                name for name, field in described.items()
                if "team" in (name or "").lower()
                and field.get("type") in {"string", "picklist", "textarea"}
            ]
            if not team_candidates:
                team_candidates = [
                    name for name, field in described.items()
                    if "team" in str(field.get("label") or "").lower()
                    and field.get("type") in {"string", "picklist", "textarea"}
                ]
            if team_candidates:
                team_field = sorted(team_candidates, key=lambda name: (name.lower() != "team__c", len(name), name))[0]
        if team_field and team_field not in selected:
            selected.append(team_field)

        owner_relation = described.get("OwnerId", {}).get("relationshipName")
        created_by_relation = described.get("CreatedById", {}).get("relationshipName")
        if owner_relation and re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", owner_relation):
            selected.append(owner_relation + ".Name")
        if created_by_relation and re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", created_by_relation):
            selected.append(created_by_relation + ".Name")

        where = ""
        if cutoff:
            where = " WHERE CreatedDate >= " + cutoff.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        soql = "SELECT " + ", ".join(dict.fromkeys(selected)) + " FROM Campaign" + where + " ORDER BY CreatedDate DESC"
        try:
            rows = await sf.query_all(soql, 5000)
        except Exception:
            # A restrictive org's relationship-field permissions must not hide
            # campaigns that are otherwise readable.
            fallback_fields = [name for name in (
                "Id", "Name", "Type", "Status", "IsActive", "CreatedDate",
                "NumberOfContacts", "NumberOfLeads", "NumberSent", "NumberOfResponses",
            ) if name in described]
            fallback_soql = "SELECT " + ", ".join(fallback_fields) + " FROM Campaign" + where + " ORDER BY CreatedDate DESC"
            rows = await sf.query_all(fallback_soql, 5000)
            team_field = ""

        campaign_rows = []
        for row in rows:
            campaign_id = row.get("Id")
            if not campaign_id:
                continue
            number_contacts = int(row.get("NumberOfContacts") or 0)
            number_leads = int(row.get("NumberOfLeads") or 0)
            responses = int(row.get("NumberOfResponses") or 0)
            sent = int(row.get("NumberSent") or 0)
            status = row.get("Status") or ("Active" if row.get("IsActive") else "Planned")
            owner = row.get(owner_relation) if owner_relation else None
            created_by = row.get(created_by_relation) if created_by_relation else None
            campaign_rows.append({
                "id": "salesforce:" + str(campaign_id),
                "salesforce_campaign_id": campaign_id,
                "salesforce_url": user.instance_url.rstrip("/") + "/lightning/r/Campaign/" + str(campaign_id) + "/view",
                "name": row.get("Name") or "Unnamed Salesforce campaign",
                "source": "Salesforce",
                "channel": row.get("Type") or "Salesforce campaign",
                "team": row.get(team_field) if team_field else None,
                "owner_name": (owner or {}).get("Name") if isinstance(owner, dict) else None,
                "created_by_name": (created_by or {}).get("Name") if isinstance(created_by, dict) else None,
                "owner_email": None,
                "member_count": number_contacts + number_leads,
                "contact_count": number_contacts,
                "lead_count": number_leads,
                "outcome_primary": str(responses) + " responses",
                "outcome_secondary": str(sent) + " sent",
                "salesforce_status": status,
                "cadence_status": None,
                "created_at": row.get("CreatedDate"),
                "local_campaign_id": None,
            })
        return campaign_rows, None
    except Exception as exc:
        return [], str(exc)[:500]


async def _campaign_performance_rows(user: User, db: Session, report: dict, cutoff):
    local_rows = report.get("campaigns", [])
    salesforce_rows, salesforce_error = await _salesforce_campaign_performance(user, db, cutoff)
    linked_ids = {
        str(item.get("salesforce_campaign_id"))
        for item in local_rows if item.get("salesforce_campaign_id")
    }
    salesforce_by_id = {
        str(item.get("salesforce_campaign_id")): item for item in salesforce_rows
    }
    for item in local_rows:
        linked = salesforce_by_id.get(str(item.get("salesforce_campaign_id") or ""))
        item["source"] = "Campaign Manager"
        item["local_campaign_id"] = item["id"]
        item["salesforce_status"] = (
            linked.get("salesforce_status") if linked
            else ("Pending" if not item.get("salesforce_campaign_id") else "Synced")
        )
        if linked:
            item["salesforce_url"] = linked.get("salesforce_url")
    native_rows = [item for item in salesforce_rows if str(item.get("salesforce_campaign_id")) not in linked_ids]
    combined = local_rows + native_rows
    combined.sort(key=lambda item: str(item.get("created_at") or ""), reverse=True)
    return combined, salesforce_error


def _report_payload(user: User, db: Session, period: str):
    cutoff = _report_cutoff(period)
    campaigns_query = db.query(Campaign).filter_by(user_id=user.id)
    if cutoff:
        campaigns_query = campaigns_query.filter(Campaign.created_at >= cutoff)
    campaigns = campaigns_query.order_by(Campaign.created_at.desc()).all()
    all_campaigns = db.query(Campaign).filter_by(user_id=user.id).all()
    campaign_ids = [item.id for item in all_campaigns]
    if not campaign_ids:
        campaign_ids = ["__no_campaigns__"]

    sends_query = db.query(EmailSendLog).filter(EmailSendLog.user_id == user.id)
    if cutoff:
        sends_query = sends_query.filter(EmailSendLog.created_at >= cutoff)
    sends = sends_query.order_by(EmailSendLog.created_at.desc()).all()
    activity_query = db.query(ActivityEvent).filter(ActivityEvent.user_id == user.id)
    if cutoff:
        activity_query = activity_query.filter(ActivityEvent.event_at >= cutoff)
    activities = activity_query.order_by(ActivityEvent.event_at.desc()).limit(5000).all()
    run_query = db.query(CampaignRun).join(Campaign, CampaignRun.campaign_id == Campaign.id).filter(Campaign.user_id == user.id)
    if cutoff:
        run_query = run_query.filter(CampaignRun.started_at >= cutoff)
    runs = run_query.order_by(CampaignRun.started_at.desc()).all()

    contacts = [contact for campaign in campaigns for contact in campaign.contacts]
    email_accepted = sum(1 for log in sends if log.status == "ACCEPTED")
    email_failed = sum(1 for log in sends if log.status == "FAILED")
    email_unknown = sum(1 for log in sends if log.status in {"UNKNOWN", "SENDING"})
    email_opened = sum(1 for event in activities if event.provider == "REPLY_IO" and event.event_type == "email_opened")
    email_replied = sum(1 for event in activities if event.provider == "REPLY_IO" and event.event_type in {"email_replied", "contact_replied"})
    email_clicked = sum(1 for event in activities if event.provider == "REPLY_IO" and event.event_type == "email_link_clicked")
    email_bounced = sum(1 for event in activities if event.provider == "REPLY_IO" and event.event_type == "email_bounced")
    opted_out = sum(1 for event in activities if event.event_type == "contact_opted_out")
    call_events = [event for event in activities if event.provider == "ORUM"]
    provider_counts = {}
    event_counts = {}
    timeline = {}
    for event in activities:
        provider_counts[event.provider] = provider_counts.get(event.provider, 0) + 1
        event_counts[event.event_type] = event_counts.get(event.event_type, 0) + 1
        key = event.event_at.date().isoformat()
        daily = timeline.setdefault(key, {"date": key, "outlook": 0, "reply": 0, "orum": 0, "replies": 0, "opens": 0, "clicks": 0})
        if event.provider == "OUTLOOK":
            daily["outlook"] += 1
        elif event.provider == "REPLY_IO":
            daily["reply"] += 1
        elif event.provider == "ORUM":
            daily["orum"] += 1
        if event.event_type in {"email_replied", "contact_replied"}:
            daily["replies"] += 1
        if event.event_type == "email_opened":
            daily["opens"] += 1
        if event.event_type == "email_link_clicked":
            daily["clicks"] += 1

    campaign_rows = []
    for campaign in campaigns:
        campaign_contacts = campaign.contacts
        campaign_runs = [run for run in runs if run.campaign_id == campaign.id]
        campaign_sends = [item for item in sends if item.campaign_id == campaign.id]
        email_accepted_count = sum(1 for item in campaign_contacts if item.email_status == "ACCEPTED")
        email_failed_count = sum(1 for item in campaign_contacts if item.email_status == "FAILED")
        email_unknown_count = sum(1 for item in campaign_contacts if item.email_status in {"UNKNOWN", "SENDING"})
        email_skipped_count = sum(1 for item in campaign_contacts if item.email_status == "SKIPPED")
        call_completed_count = sum(1 for item in campaign_contacts if item.call_status == "COMPLETED")
        call_failed_count = sum(1 for item in campaign_contacts if item.call_status == "FAILED")
        team_value = (campaign.filters or {}).get("team")
        if not team_value and settings.sf_campaign_team_field:
            team_value = (campaign.salesforce_fields or {}).get(settings.sf_campaign_team_field)
        owner_user = campaign.owner
        channel_outcome = (
            (str(email_accepted_count) + " accepted",
             str(email_failed_count) + " failed · " + str(sum(1 for item in campaign_contacts if item.email_status == "NOT_SENT")) + " queued")
            if campaign.channel == "EMAIL" else
            (str(call_completed_count) + " completed",
             str(call_failed_count) + " failed · " + str(sum(1 for item in campaign_contacts if item.call_status == "NOT_STARTED")) + " queued")
        )
        campaign_rows.append({
            "id": campaign.id, "local_campaign_id": campaign.id,
            "salesforce_campaign_id": campaign.salesforce_campaign_id,
            "name": campaign.name, "channel": campaign.channel,
            "status": campaign.status, "archived": campaign.archived_at is not None,
            "created_at": campaign.created_at.isoformat(),
            "source": "Campaign Manager",
            "team": team_value,
            "owner_name": (owner_user.display_name or owner_user.username) if owner_user else None,
            "created_by_name": (owner_user.display_name or owner_user.username) if owner_user else None,
            "owner_email": owner_user.username if owner_user else None,
            "member_count": len(campaign_contacts), "contact_count": len(campaign_contacts), "lead_count": 0,
            "outcome_primary": channel_outcome[0], "outcome_secondary": channel_outcome[1],
            "salesforce_status": "Pending" if not campaign.salesforce_campaign_id else ("Completed" if campaign.sync_status == "COMPLETED" else campaign.sync_status.title()),
            "account_count": len({item.salesforce_account_id for item in campaign_contacts if item.salesforce_account_id}),
            "email_accepted": email_accepted_count,
            "email_failed": email_failed_count,
            "email_unknown": email_unknown_count,
            "email_skipped": email_skipped_count,
            "call_completed": call_completed_count,
            "call_failed": call_failed_count,
            "cadence_status": campaign.cadence.status if campaign.cadence else None,
            "cadence_runs": len(campaign_runs),
        })

    return {
        "range": period,
        "summary": {
            "campaign_count": len(campaigns),
            "total_campaign_count": len(all_campaigns),
            "active_campaign_count": sum(1 for item in campaigns if item.status not in {"ARCHIVED", "COMPLETED"}),
            "archived_campaign_count": sum(1 for item in all_campaigns if item.archived_at is not None),
            "contact_count": len(contacts),
            "account_count": len({item.salesforce_account_id for item in contacts if item.salesforce_account_id}),
            "email_accepted": email_accepted,
            "email_failed": email_failed,
            "email_unknown": email_unknown,
            "email_opened": email_opened,
            "email_replied": email_replied,
            "email_clicked": email_clicked,
            "email_bounced": email_bounced,
            "opted_out": opted_out,
            "call_completed": sum(1 for item in contacts if item.call_status == "COMPLETED"),
            "call_failed": sum(1 for item in contacts if item.call_status == "FAILED"),
            "call_events": len(call_events),
            "cadence_runs": len(runs),
            "cadence_accepted": sum(run.accepted_count for run in runs),
            "cadence_failed": sum(run.failed_count for run in runs),
        },
        "campaigns": campaign_rows,
        "providers": [{"provider": key, "events": value} for key, value in sorted(provider_counts.items())],
        "event_types": [{"event_type": key, "events": value} for key, value in sorted(event_counts.items(), key=lambda item: item[1], reverse=True)],
        "timeline": sorted(timeline.values(), key=lambda item: item["date"]),
        "recent_activities": [{
            "id": item.id, "campaign_id": item.campaign_id, "provider": item.provider,
            "event_type": item.event_type, "event_at": item.event_at.isoformat(),
            "contact_email": item.contact_email, "contact_id": item.salesforce_contact_id,
            "sync_status": item.sync_status, "salesforce_task_id": item.salesforce_task_id,
            "error": (item.payload or {}).get("_sync_error"),
        } for item in activities[:100]],
        "cadence_runs": [{
            "id": item.id, "campaign_id": item.campaign_id, "run_number": item.run_number,
            "status": item.status, "trigger": item.trigger, "attempted_count": item.attempted_count,
            "accepted_count": item.accepted_count, "failed_count": item.failed_count,
            "skipped_count": item.skipped_count, "unknown_count": item.unknown_count,
            "started_at": item.started_at.isoformat(),
            "finished_at": item.finished_at.isoformat() if item.finished_at else None,
            "error": item.error,
        } for item in runs[:100]],
    }

@router.get("/api/reports/summary")
async def report_summary(request: Request, period: str = Query("30d"), db: Session = Depends(get_db)):
    user = require_user(request, db)
    result = _report_payload(user, db, period)
    summary = result["summary"]
    return {
        "campaign_count": summary["campaign_count"],
        "contact_count": summary["contact_count"],
        "email_accepted": summary["email_accepted"],
        "email_failed": summary["email_failed"],
        "campaigns": result["campaigns"],
        **result,
    }

@router.get("/api/reports/analytics")
async def report_analytics(request: Request, period: str = Query("30d"), db: Session = Depends(get_db)):
    user = require_user(request, db)
    result = _report_payload(user, db, period)
    cutoff = _report_cutoff(period)
    combined, salesforce_error = await _campaign_performance_rows(user, db, result, cutoff)
    result["campaign_performance"] = combined
    result["salesforce_campaign_error"] = salesforce_error
    result["summary"]["campaign_count"] = len(combined)
    result["summary"]["total_campaign_count"] = len(combined)
    result["summary"]["active_campaign_count"] = sum(
        1 for item in combined
        if str(
            (item.get("status") if item.get("source") == "Campaign Manager" else item.get("salesforce_status")) or ""
        ).upper() not in {"ARCHIVED", "COMPLETED", "INACTIVE"}
    )
    return result

@router.get("/api/reports/export.csv")
async def report_export(request: Request, period: str = Query("30d"), db: Session = Depends(get_db)):
    user = require_user(request, db)
    result = _report_payload(user, db, period)
    import csv
    import io
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Campaign", "Channel", "Campaign Status", "Salesforce Contact ID", "Account", "Contact", "Email", "Email Status", "Call Status", "Last Error"])
    campaign_ids = [item["id"] for item in result["campaigns"]]
    campaigns = db.query(Campaign).filter(Campaign.user_id == user.id, Campaign.id.in_(campaign_ids or ["__none__"])).all()
    for campaign in campaigns:
        for contact in campaign.contacts:
            writer.writerow([campaign.name, campaign.channel, campaign.status, contact.salesforce_contact_id,
                contact.account_name or "", " ".join(part for part in [contact.first_name, contact.last_name] if part),
                contact.email or "", contact.email_status, contact.call_status, contact.last_error or ""])

    performance_rows, _ = await _campaign_performance_rows(user, db, result, _report_cutoff(period))
    writer.writerow([])
    writer.writerow(["CAMPAIGN PERFORMANCE"])
    writer.writerow(["Campaign", "Source", "Channel / Type", "Team", "Owner", "Created By", "Members", "Contacts", "Leads", "Outcome", "Salesforce Status", "Cadence", "Created"])
    for item in performance_rows:
        writer.writerow([
            item.get("name") or "", item.get("source") or "", item.get("channel") or "",
            item.get("team") or "", item.get("owner_name") or "", item.get("created_by_name") or "",
            item.get("member_count") or 0, item.get("contact_count") or 0, item.get("lead_count") or 0,
            (item.get("outcome_primary") or "") + " · " + (item.get("outcome_secondary") or ""),
            item.get("salesforce_status") or "", item.get("cadence_status") or "",
            item.get("created_at") or "",
        ])
    return StreamingResponse(iter([output.getvalue()]), media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=campaign-manager-report-" + result["range"] + ".csv"})
@router.get("/api/integrations/outlook/status")
async def outlook_status(request: Request, db: Session = Depends(get_db)):
    require_user(request, db)
    try:
        identity = await verify_power_automate()
        return {"connected": True, "sender_email": identity["sender_email"], "display_name": identity["display_name"]}
    except Exception as exc:
        return {"connected": False, "error": str(exc)}

@router.post("/api/integrations/salesforce/sync-outlook-activities")
async def sync_outlook_activities(request: Request, limit: int = Query(50, ge=1, le=200), db: Session = Depends(get_db)):
    user = require_user(request, db)
    pending = db.query(ActivityEvent).filter(ActivityEvent.user_id == user.id, ActivityEvent.provider == "OUTLOOK", ActivityEvent.sync_status.in_(["FAILED", "PENDING"])).order_by(ActivityEvent.created_at.asc()).limit(limit).all()
    sf = SalesforceClient(user, db)
    synced = failed = skipped = 0
    for activity in pending:
        campaign = db.query(Campaign).filter_by(id=activity.campaign_id, user_id=user.id).one_or_none() if activity.campaign_id else None
        contact = db.query(CampaignContact).filter_by(campaign_id=campaign.id, salesforce_contact_id=activity.salesforce_contact_id).one_or_none() if campaign and activity.salesforce_contact_id else None
        if not campaign or not contact:
            activity.sync_status = "UNMATCHED"
            skipped += 1
            continue
        payload = activity.payload if isinstance(activity.payload, dict) else {}
        contact_data = {
            "salesforce_contact_id": contact.salesforce_contact_id,
            "salesforce_account_id": contact.salesforce_account_id,
            "email": contact.email, "first_name": contact.first_name, "last_name": contact.last_name,
            "account_name": contact.account_name, "account_industry": contact.account_industry,
        }
        try:
            task_id, _ = await log_outlook_email_task(sf, campaign, contact_data, str(payload.get("subject") or campaign.name), str(payload.get("sender") or user.username or ""), activity.event_at.isoformat())
            activity.salesforce_task_id = task_id
            activity.sync_status = "SYNCED"
            synced += 1
        except Exception as exc:
            activity.sync_status = "FAILED"
            activity.payload = {**payload, "_sync_error": str(exc)[:1000]}
            failed += 1
    db.commit()
    return {"checked": len(pending), "synced": synced, "failed": failed, "unmatched": skipped}
@router.get("/api/integrations/reply/status")
async def reply_status(request: Request, db: Session = Depends(get_db)):
    require_user(request,db)
    try: return {"connected":True,"identity":await ReplyClient().verify()}
    except Exception as exc: return {"connected":False,"error":str(exc)}

@router.post("/api/integrations/reply/sync")
async def reply_sync(request: Request, since: str = Query(...), until: str = Query(...), db: Session = Depends(get_db)):
    user = require_user(request, db)
    all_items = []
    skip = 0
    pages = 0
    has_more = True
    try:
        while has_more and pages < 50:
            data = await ReplyClient().email_activity(since, until, top=100, skip=skip)
            page_items = data.get("items", []) if isinstance(data, dict) else []
            all_items.extend(item for item in page_items if isinstance(item, dict))
            pages += 1
            has_more = bool(data.get("hasMore", False)) if isinstance(data, dict) else False
            skip += len(page_items)
            if not page_items:
                break
    except Exception as exc:
        raise HTTPException(502, "Reply.io activity retrieval failed: " + str(exc))
    counts = {"stored": 0, "synced": 0, "unmatched": 0, "ambiguous": 0, "failed": 0, "duplicates": 0}
    for item in all_items:
        base_id = str(item.get("id") or item.get("eventId") or stable_event_hash(item))
        event_types = []
        if item.get("deliveryDate") or item.get("isDelivered"):
            event_types.append("email_sent")
        if item.get("isOpened"):
            event_types.append("email_opened")
        if item.get("isClicked"):
            event_types.append("email_link_clicked")
        if item.get("isReplied"):
            event_types.append("email_replied")
        if item.get("isBounced"):
            event_types.append("email_bounced")
        if item.get("isOptedOut"):
            event_types.append("contact_opted_out")
        if item.get("isInterested"):
            event_types.append("email_interested")
        if not event_types:
            event_types.append("email_sent")
        email = item.get("email")
        email = email.strip() if isinstance(email, str) and email.strip() else None
        for event_type in dict.fromkeys(event_types):
            event_id = base_id + ":" + event_type
            result = await ingest_reply_activity(
                db=db, user=user, external_id=event_id, event_type=event_type,
                event_at=item.get("deliveryDate") if isinstance(item.get("deliveryDate"), str) else None,
                contact_email=email, payload=item,
            )
            if result.get("duplicate"):
                counts["duplicates"] += 1
            else:
                counts["stored"] += 1
                status = result.get("status")
                if status in counts:
                    counts[status] += 1
                if email:
                    campaign_match = (
                        db.query(Campaign)
                        .join(CampaignContact, CampaignContact.campaign_id == Campaign.id)
                        .filter(
                            Campaign.user_id == user.id,
                            CampaignContact.email.ilike(email),
                        )
                        .order_by(Campaign.created_at.desc())
                        .first()
                    )
                    if campaign_match:
                        stored_event = db.query(ActivityEvent).filter_by(
                            provider="REPLY_IO", external_id=event_id,
                        ).one_or_none()
                        if stored_event and stored_event.campaign_id is None:
                            stored_event.campaign_id = campaign_match.id
                            db.commit()
    return {"received": len(all_items), "pages": pages, **counts, "has_more": has_more}


def _cadence_dict(cadence: CampaignCadence | None):
    if cadence is None:
        return None
    return {
        "id": cadence.id,
        "status": cadence.status,
        "frequency": cadence.frequency,
        "interval": cadence.interval,
        "days_of_week": cadence.days_of_week or [],
        "send_time": cadence.send_time,
        "time_zone": cadence.time_zone,
        "start_date": cadence.start_date,
        "max_runs": cadence.max_runs,
        "run_count": cadence.run_count,
        "next_run_at": cadence.next_run_at.isoformat() if cadence.next_run_at else None,
        "last_run_started_at": cadence.last_run_started_at.isoformat() if cadence.last_run_started_at else None,
        "last_run_at": cadence.last_run_at.isoformat() if cadence.last_run_at else None,
        "last_run_status": cadence.last_run_status,
        "last_run_summary": cadence.last_run_summary,
        "last_run_error": cadence.last_run_error,
        "email_config": {
            "subject": (cadence.email_config or {}).get("subject", ""),
            "html": (cadence.email_config or {}).get("html", ""),
            "cc": (cadence.email_config or {}).get("cc", []),
            "bcc": (cadence.email_config or {}).get("bcc", []),
            "attachments": [
                {"name": item.get("name"), "contentType": item.get("contentType")}
                for item in (cadence.email_config or {}).get("attachments", [])
            ],
        },
    }

def _audit(db: Session, user: User, campaign: Campaign, action: str, metadata: dict | None = None):
    db.add(CampaignAudit(
        campaign_id=campaign.id,
        user_id=user.id,
        action=action,
        metadata_json=metadata or {},
    ))

@router.get("/api/campaigns/{campaign_id}")
async def campaign_detail(campaign_id: str, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    campaign = db.query(Campaign).filter_by(id=campaign_id, user_id=user.id).one_or_none()
    if not campaign:
        raise HTTPException(404, "Campaign not found.")
    activities = db.query(ActivityEvent).filter_by(user_id=user.id, campaign_id=campaign.id).order_by(ActivityEvent.event_at.desc()).limit(250).all()
    runs = db.query(CampaignRun).filter_by(campaign_id=campaign.id).order_by(CampaignRun.started_at.desc()).limit(100).all()
    contacts = [{
        "salesforce_contact_id": item.salesforce_contact_id,
        "salesforce_account_id": item.salesforce_account_id,
        "name": " ".join(part for part in [item.first_name, item.last_name] if part),
        "first_name": item.first_name, "last_name": item.last_name,
        "email": item.email, "phone": item.phone, "mobile_phone": item.mobile_phone,
        "account_name": item.account_name, "account_industry": item.account_industry,
        "status": item.status, "email_status": item.email_status,
        "email_sent_at": item.email_sent_at.isoformat() if item.email_sent_at else None,
        "call_status": item.call_status,
        "call_attempted_at": item.call_attempted_at.isoformat() if item.call_attempted_at else None,
        "call_result": item.call_result, "last_error": item.last_error,
    } for item in campaign.contacts]
    account_map = {}
    for contact in contacts:
        key = contact["salesforce_account_id"] or "NO_ACCOUNT"
        account_map.setdefault(key, {"salesforce_account_id": contact["salesforce_account_id"],
            "name": contact["account_name"] or "No account", "contact_count": 0})
        account_map[key]["contact_count"] += 1
    return {
        "campaign": {
            "id": campaign.id, "name": campaign.name, "channel": campaign.channel,
            "status": campaign.status, "archived_at": campaign.archived_at.isoformat() if campaign.archived_at else None,
            "filters": campaign.filters, "salesforce_fields": campaign.salesforce_fields or {}, "lookback_days": campaign.lookback_days,
            "salesforce_campaign_id": campaign.salesforce_campaign_id, "salesforce_sync_status": campaign.sync_status,
            "created_at": campaign.created_at.isoformat(), "updated_at": campaign.updated_at.isoformat(),
            "contact_count": len(contacts), "associated_account_count": len(account_map),
            "email_accepted_count": sum(1 for x in contacts if x["email_status"] == "ACCEPTED"),
            "email_failed_count": sum(1 for x in contacts if x["email_status"] == "FAILED"),
            "email_unknown_count": sum(1 for x in contacts if x["email_status"] in {"UNKNOWN", "SENDING"}),
            "email_skipped_count": sum(1 for x in contacts if x["email_status"] == "SKIPPED"),
            "call_completed_count": sum(1 for x in contacts if x["call_status"] == "COMPLETED"),
            "call_failed_count": sum(1 for x in contacts if x["call_status"] == "FAILED"),
            "cadence": _cadence_dict(campaign.cadence),
        },
        "accounts": list(account_map.values()),
        "contacts": contacts,
        "activities": [{
            "id": item.id, "provider": item.provider, "event_type": item.event_type,
            "event_at": item.event_at.isoformat(), "contact_email": item.contact_email,
            "salesforce_contact_id": item.salesforce_contact_id, "sync_status": item.sync_status,
            "salesforce_task_id": item.salesforce_task_id,
            "error": (item.payload or {}).get("_sync_error"),
        } for item in activities],
        "runs": [{
            "id": item.id, "run_number": item.run_number, "trigger": item.trigger,
            "status": item.status, "attempted_count": item.attempted_count,
            "accepted_count": item.accepted_count, "failed_count": item.failed_count,
            "skipped_count": item.skipped_count, "unknown_count": item.unknown_count,
            "error": item.error, "started_at": item.started_at.isoformat(),
            "finished_at": item.finished_at.isoformat() if item.finished_at else None,
        } for item in runs],
    }

@router.post("/api/campaigns/{campaign_id}/contacts")
async def add_contacts_to_campaign(campaign_id: str, body: CampaignAddContacts, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    campaign = db.query(Campaign).filter_by(id=campaign_id, user_id=user.id).one_or_none()
    if not campaign:
        raise HTTPException(404, "Campaign not found.")
    if campaign.status == "ARCHIVED":
        raise HTTPException(409, "Restore this campaign before adding contacts.")
    if campaign.cadence and campaign.cadence.status in {"ACTIVE", "RUNNING"}:
        raise HTTPException(409, "Pause the active email cadence before adding contacts.")
    if len(set(body.contact_ids)) != len(body.contact_ids):
        raise HTTPException(422, "Duplicate Contact IDs were submitted. Remove duplicates and try again.")
    if any(not re.fullmatch(r"[A-Za-z0-9]{15}(?:[A-Za-z0-9]{3})?", item) for item in body.contact_ids):
        raise HTTPException(422, "One or more Salesforce Contact IDs are invalid.")

    current_ids = {item.salesforce_contact_id for item in campaign.contacts}
    already_present = [item for item in body.contact_ids if item in current_ids]
    new_ids = [item for item in body.contact_ids if item not in current_ids]
    if not new_ids:
        return {
            "campaign_id": campaign.id,
            "added_count": 0,
            "already_present_count": len(already_present),
            "total_contacts": len(current_ids),
            "message": "All selected contacts are already part of this campaign.",
        }
    if len(campaign.contacts) + len(new_ids) > settings.max_campaign_audience_contacts:
        raise HTTPException(409, "This campaign has reached its configured audience capacity of " + str(settings.max_campaign_audience_contacts) + " contacts.")

    sf = SalesforceClient(user, db)
    eligible = []
    excluded = []
    for offset in range(0, len(new_ids), settings.max_campaign_contacts):
        batch = new_ids[offset:offset + settings.max_campaign_contacts]
        try:
            batch_eligible, batch_excluded = await validate_contacts(sf, batch, campaign.channel, body.lookback_days)
        except Exception as exc:
            raise HTTPException(422, "Contact eligibility could not be revalidated: " + str(exc))
        eligible.extend(batch_eligible)
        excluded.extend(batch_excluded)
    if excluded:
        return JSONResponse(status_code=409, content={
            "message": "Some selected contacts did not pass the campaign's latest eligibility checks. No contacts were added.",
            "eligible": eligible,
            "excluded": excluded,
        })

    for item in eligible:
        db.add(CampaignContact(
            campaign_id=campaign.id,
            salesforce_contact_id=item["salesforce_contact_id"],
            salesforce_account_id=item.get("salesforce_account_id"),
            first_name=item.get("first_name"),
            last_name=item.get("last_name"),
            email=item.get("email"),
            phone=item.get("phone"),
            mobile_phone=item.get("mobile_phone"),
            account_name=item.get("account_name"),
            account_industry=item.get("account_industry"),
        ))
    campaign.lookback_days = body.lookback_days
    campaign.filters = body.filters
    campaign.updated_at = datetime.now(timezone.utc)
    _audit(db, user, campaign, "CONTACTS_ADDED", {
        "added_contact_ids": [item["salesforce_contact_id"] for item in eligible],
        "already_present_count": len(already_present),
        "lookback_days": body.lookback_days,
        "filters": body.filters,
    })
    db.commit()
    return {
        "campaign_id": campaign.id,
        "added_count": len(eligible),
        "already_present_count": len(already_present),
        "total_contacts": len(current_ids) + len(eligible),
        "added_contact_ids": [item["salesforce_contact_id"] for item in eligible],
    }

@router.patch("/api/campaigns/{campaign_id}")
async def update_campaign(campaign_id: str, body: CampaignUpdate, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    campaign = db.query(Campaign).filter_by(id=campaign_id, user_id=user.id).one_or_none()
    if not campaign:
        raise HTTPException(404, "Campaign not found.")
    if campaign.cadence and campaign.cadence.status == "RUNNING":
        raise HTTPException(409, "A campaign cannot be edited while a cadence run is in progress.")
    if body.name is None and body.lookback_days is None and body.filters is None and body.salesforce_fields is None and body.contact_ids is None and body.status is None:
        raise HTTPException(422, "Provide at least one campaign field to update.")
    if body.contact_ids is not None:
        if len(body.contact_ids) > settings.max_campaign_audience_contacts:
            raise HTTPException(422, "The selected audience exceeds the configured campaign capacity.")
        if len(set(body.contact_ids)) != len(body.contact_ids):
            raise HTTPException(422, "Duplicate Contact IDs are not allowed.")
        if any(not re.fullmatch(r"[A-Za-z0-9]{15}(?:[A-Za-z0-9]{3})?", item) for item in body.contact_ids):
            raise HTTPException(422, "One or more Contact IDs are invalid.")
        current = {item.salesforce_contact_id: item for item in campaign.contacts}
        requested = set(body.contact_ids)
        protected = [
            item.salesforce_contact_id for item in campaign.contacts
            if item.salesforce_contact_id not in requested
            and (item.email_status in {"ACCEPTED", "UNKNOWN", "SENDING"} or item.call_status == "COMPLETED")
        ]
        if protected:
            raise HTTPException(409, "Contacts with completed or uncertain outreach cannot be removed from the campaign: " + ", ".join(protected))

        # Existing campaign contacts are retained as-is so their delivery states,
        # provider history and Salesforce activity are not reset by audience edits.
        new_ids = [item for item in body.contact_ids if item not in current]
        lookback = body.lookback_days or campaign.lookback_days
        eligible = []
        excluded = []
        sf = SalesforceClient(user, db)
        for offset in range(0, len(new_ids), settings.max_campaign_contacts):
            batch = new_ids[offset:offset + settings.max_campaign_contacts]
            try:
                batch_eligible, batch_excluded = await validate_contacts(sf, batch, campaign.channel, lookback)
            except Exception as exc:
                raise HTTPException(422, "New contact eligibility could not be revalidated: " + str(exc))
            eligible.extend(batch_eligible)
            excluded.extend(batch_excluded)
        if excluded:
            return JSONResponse(status_code=409, content={"message": "The updated selection contains ineligible contacts.", "eligible": eligible, "excluded": excluded})
        for item in eligible:
            db.add(CampaignContact(
                campaign_id=campaign.id, salesforce_contact_id=item["salesforce_contact_id"],
                salesforce_account_id=item.get("salesforce_account_id"), first_name=item.get("first_name"),
                last_name=item.get("last_name"), email=item.get("email"), phone=item.get("phone"),
                mobile_phone=item.get("mobile_phone"), account_name=item.get("account_name"),
                account_industry=item.get("account_industry"),
            ))
        for old_id, saved in current.items():
            if old_id not in requested:
                db.delete(saved)
    if body.name is not None:
        campaign.name = body.name.strip()
    if body.lookback_days is not None:
        campaign.lookback_days = body.lookback_days
    if body.filters is not None:
        campaign.filters = body.filters
    if body.salesforce_fields is not None:
        campaign.salesforce_fields = body.salesforce_fields
    if body.status is not None:
        campaign.status = body.status
        campaign.archived_at = datetime.now(timezone.utc) if body.status == "ARCHIVED" else None
        if body.status == "ARCHIVED" and campaign.cadence and campaign.cadence.status == "ACTIVE":
            campaign.cadence.status = "PAUSED"
            campaign.cadence.next_run_at = None
    campaign.updated_at = datetime.now(timezone.utc)
    _audit(db, user, campaign, "CAMPAIGN_UPDATED", {
        "name_changed": body.name is not None, "contacts_changed": body.contact_ids is not None,
        "new_contact_count": len(new_ids) if body.contact_ids is not None else 0,
        "status": body.status, "lookback_days": body.lookback_days,
    })
    db.commit()
    return {"id": campaign.id, "name": campaign.name, "status": campaign.status, "contacts": len(campaign.contacts), "updated_at": campaign.updated_at.isoformat()}

@router.delete("/api/campaigns/{campaign_id}")
async def archive_campaign(campaign_id: str, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    campaign = db.query(Campaign).filter_by(id=campaign_id, user_id=user.id).one_or_none()
    if not campaign:
        raise HTTPException(404, "Campaign not found.")
    if campaign.cadence and campaign.cadence.status == "RUNNING":
        raise HTTPException(409, "Wait for the current cadence run to finish before archiving this campaign.")
    campaign.status = "ARCHIVED"
    campaign.archived_at = datetime.now(timezone.utc)
    if campaign.cadence and campaign.cadence.status == "ACTIVE":
        campaign.cadence.status = "PAUSED"
        campaign.cadence.next_run_at = None
    _audit(db, user, campaign, "CAMPAIGN_ARCHIVED", {"salesforce_campaign_id": campaign.salesforce_campaign_id})
    db.commit()
    return {"archived": True, "id": campaign.id, "status": campaign.status}

@router.get("/api/campaigns/{campaign_id}/cadence")
async def get_campaign_cadence(campaign_id: str, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    campaign = db.query(Campaign).filter_by(id=campaign_id, user_id=user.id).one_or_none()
    if not campaign:
        raise HTTPException(404, "Campaign not found.")
    runs = db.query(CampaignRun).filter_by(campaign_id=campaign.id).order_by(CampaignRun.started_at.desc()).limit(50).all()
    return {"cadence": _cadence_dict(campaign.cadence), "runs": [{
        "id": run.id, "run_number": run.run_number, "status": run.status,
        "attempted_count": run.attempted_count, "accepted_count": run.accepted_count,
        "failed_count": run.failed_count, "skipped_count": run.skipped_count,
        "unknown_count": run.unknown_count, "error": run.error,
        "started_at": run.started_at.isoformat(),
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
    } for run in runs]}

@router.post("/api/campaigns/{campaign_id}/cadence")
async def create_or_update_cadence(campaign_id: str, body: CadenceCreate, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    campaign = db.query(Campaign).filter_by(id=campaign_id, user_id=user.id).one_or_none()
    if not campaign:
        raise HTTPException(404, "Campaign not found.")
    if campaign.channel != "EMAIL":
        raise HTTPException(409, "Email cadence is only available for email campaigns.")
    if not campaign.contacts or len(campaign.contacts) > settings.max_campaign_audience_contacts:
        raise HTTPException(409, "This campaign has no contacts or exceeds the configured audience capacity.")
    if campaign.status == "ARCHIVED":
        raise HTTPException(409, "Restore the archived campaign before creating a cadence.")
    if any(item.email_status in {"UNKNOWN", "SENDING"} for item in campaign.contacts):
        raise HTTPException(409, "Resolve UNKNOWN/SENDING email outcomes before scheduling an automatic cadence.")
    current = campaign.cadence
    if current and current.status in {"ACTIVE", "RUNNING"}:
        raise HTTPException(409, "This campaign already has an active cadence. Pause or cancel it before replacing the schedule.")
    clean_html = sanitize_email_html(body.html)
    if not clean_html:
        raise HTTPException(422, "The email body is empty after HTML sanitization.")
    total_bytes = 0
    stored_attachments = []
    for item in body.attachments:
        try:
            decoded = base64.b64decode(item.contentBytes, validate=True)
        except Exception:
            raise HTTPException(422, "Attachment " + item.name + " is not valid Base64.")
        total_bytes += len(decoded)
        stored_attachments.append(item.model_dump())
    if total_bytes > 2_800_000:
        raise HTTPException(413, "Keep combined cadence attachment size under 2.8 MB.")
    try:
        first_run = next_cadence_run_at(body.frequency, body.interval, body.days_of_week, body.send_time,
                                        body.time_zone, body.start_date, after=datetime.now(timezone.utc))
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    now = datetime.now(timezone.utc)
    if current:
        current.status = "ACTIVE"
        current.frequency = body.frequency
        current.interval = body.interval
        current.days_of_week = sorted(set(body.days_of_week))
        current.send_time = body.send_time
        current.time_zone = body.time_zone
        current.start_date = body.start_date
        current.max_runs = body.max_runs
        current.run_count = 0
        current.next_run_at = first_run
        current.last_run_started_at = None
        current.last_run_at = None
        current.last_run_status = None
        current.last_run_summary = None
        current.last_run_error = None
        current.email_config = {"subject": body.subject, "html": clean_html, "cc": body.cc, "bcc": body.bcc, "attachments": stored_attachments}
        current.lease_owner = None
        current.lease_expires_at = None
        current.updated_at = now
        cadence = current
    else:
        cadence = CampaignCadence(
            campaign_id=campaign.id, status="ACTIVE", frequency=body.frequency, interval=body.interval,
            days_of_week=sorted(set(body.days_of_week)), send_time=body.send_time, time_zone=body.time_zone,
            start_date=body.start_date, max_runs=body.max_runs, run_count=0, next_run_at=first_run,
            email_config={"subject": body.subject, "html": clean_html, "cc": body.cc, "bcc": body.bcc, "attachments": stored_attachments},
        )
        db.add(cadence)
    campaign.status = "READY"
    _audit(db, user, campaign, "CADENCE_CREATED", {"frequency": body.frequency, "interval": body.interval, "time_zone": body.time_zone, "next_run_at": first_run.isoformat()})
    db.commit()
    return {"cadence": _cadence_dict(cadence), "message": "Cadence saved. First run: " + first_run.isoformat()}

@router.patch("/api/campaigns/{campaign_id}/cadence")
async def update_campaign_cadence(campaign_id: str, body: CadenceAction, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    campaign = db.query(Campaign).filter_by(id=campaign_id, user_id=user.id).one_or_none()
    if not campaign:
        raise HTTPException(404, "Campaign not found.")
    cadence = campaign.cadence
    if not cadence:
        raise HTTPException(404, "This campaign does not have a cadence.")
    if body.action == "pause":
        if cadence.status != "ACTIVE":
            raise HTTPException(409, "Only an active cadence can be paused.")
        cadence.status = "PAUSED"
        cadence.next_run_at = None
    elif body.action == "resume":
        if cadence.status not in {"PAUSED", "FAILED"}:
            raise HTTPException(409, "Only a paused or failed cadence can be resumed.")
        unknown = [item.salesforce_contact_id for item in campaign.contacts if item.email_status in {"UNKNOWN", "SENDING"}]
        if unknown:
            raise HTTPException(409, "Resolve these uncertain email outcomes from Outlook Sent Items before resuming: " + ", ".join(unknown))
        if cadence.run_count >= cadence.max_runs:
            raise HTTPException(409, "This cadence has reached max_runs. Create a new schedule to continue.")
        try:
            cadence.next_run_at = next_cadence_run_at(cadence.frequency, cadence.interval, cadence.days_of_week or [],
                cadence.send_time, cadence.time_zone, cadence.start_date, after=datetime.now(timezone.utc))
        except ValueError as exc:
            raise HTTPException(422, str(exc))
        cadence.status = "ACTIVE"
        cadence.lease_owner = None
        cadence.lease_expires_at = None
    else:
        if cadence.status == "RUNNING":
            raise HTTPException(409, "A cadence run is active; wait for it to finish before cancelling.")
        cadence.status = "CANCELLED"
        cadence.next_run_at = None
    cadence.updated_at = datetime.now(timezone.utc)
    _audit(db, user, campaign, "CADENCE_" + body.action.upper(), {"cadence_id": cadence.id})
    db.commit()
    return {"cadence": _cadence_dict(cadence), "message": "Cadence " + body.action + " successful."}

@router.post("/api/campaigns/{campaign_id}/contacts/{contact_id}/reconcile-delivery")
async def reconcile_delivery(campaign_id: str, contact_id: str, body: DeliveryReconcile, request: Request, db: Session = Depends(get_db)):
    user = require_user(request, db)
    campaign = db.query(Campaign).filter_by(id=campaign_id, user_id=user.id).one_or_none()
    if not campaign:
        raise HTTPException(404, "Campaign not found.")
    if campaign.cadence and campaign.cadence.status == "RUNNING":
        raise HTTPException(409, "Wait for the cadence run to finish before reconciling delivery.")
    contact = db.query(CampaignContact).filter_by(campaign_id=campaign.id, salesforce_contact_id=contact_id).one_or_none()
    if not contact:
        raise HTTPException(404, "Campaign contact not found.")
    if contact.email_status not in {"UNKNOWN", "SENDING"}:
        raise HTTPException(409, "Only UNKNOWN/SENDING email results need reconciliation.")
    if body.outcome == "ACCEPTED":
        contact.email_status = "ACCEPTED"
        contact.email_sent_at = datetime.now(timezone.utc)
        contact.last_error = body.note.strip() or "User confirmed the message appears in Outlook Sent Items."
        latest = db.query(EmailSendLog).filter_by(campaign_id=campaign.id, salesforce_contact_id=contact_id).order_by(EmailSendLog.created_at.desc()).first()
        if latest and latest.status in {"UNKNOWN", "SENDING"}:
            latest.status = "ACCEPTED"
            latest.sent_at = contact.email_sent_at
            latest.failure_reason = None
    else:
        contact.email_status = "NOT_SENT"
        contact.email_sent_at = None
        contact.last_error = body.note.strip() or "User checked Outlook Sent Items and confirmed the message was not sent."
        latest = db.query(EmailSendLog).filter_by(campaign_id=campaign.id, salesforce_contact_id=contact_id).order_by(EmailSendLog.created_at.desc()).first()
        if latest and latest.status in {"UNKNOWN", "SENDING"}:
            latest.status = "FAILED"
            latest.failure_reason = "Manually reconciled: confirmed not sent. " + body.note.strip()
    _audit(db, user, campaign, "EMAIL_DELIVERY_RECONCILED", {"contact_id": contact_id, "outcome": body.outcome})
    db.commit()
    return {"contact_id": contact_id, "email_status": contact.email_status, "message": "Delivery result reconciled. Daily quota remains consumed for this attempt."}
