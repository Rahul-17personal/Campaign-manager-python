import re
from datetime import datetime, timedelta, timezone
from app.config import settings
from app.salesforce import SalesforceClient, soql_in, valid_field

def is_valid_email(value: str) -> bool:
    candidate = (value or "").strip()
    if not candidate or any(ch.isspace() for ch in candidate) or candidate.count("@") != 1:
        return False
    local, domain = candidate.rsplit("@", 1)
    return bool(local and "." in domain and not domain.startswith(".") and not domain.endswith("."))

async def validate_contacts(sf: SalesforceClient, contact_ids: list[str], channel: str, lookback_days: int | None = None) -> tuple[list[dict], list[dict]]:
    channel = channel.upper()
    if channel not in {"EMAIL", "CALL"}:
        raise ValueError("Campaign channel must be EMAIL or CALL.")
    if not contact_ids:
        raise ValueError("Select at least one contact.")
    if len(contact_ids) > settings.max_campaign_contacts:
        raise ValueError(f"A campaign batch cannot exceed {settings.max_campaign_contacts} contacts.")
    if len(set(contact_ids)) != len(contact_ids):
        raise ValueError("Duplicate Salesforce Contact IDs are not allowed.")
    if any(not re.fullmatch(r"[A-Za-z0-9]{15}(?:[A-Za-z0-9]{3})?", x) for x in contact_ids):
        raise ValueError("One or more Salesforce Contact IDs are invalid.")

    days = max(1, min(int(lookback_days or settings.engagement_lookback_days), 3650))
    described = await sf.describe("Contact")
    readable = {x["name"] for x in described.get("fields", [])}
    names = {
        "name":"Name", "account":"AccountId", "email":settings.sf_contact_email_field,
        "phone":settings.sf_contact_phone_field, "mobile":settings.sf_contact_mobile_phone_field,
        "optout":settings.sf_contact_opt_out_field, "dnc":settings.sf_contact_do_not_call_field,
        "first":"FirstName", "last":"LastName",
    }
    required = [names["name"], names["account"], names["email" if channel == "EMAIL" else "mobile"],
                names["optout" if channel == "EMAIL" else "dnc"]]
    missing = [valid_field(x) for x in required if x not in readable]
    if missing:
        raise RuntimeError("Eligibility cannot be verified. Salesforce fields are missing or unreadable: " + ", ".join(missing))
    selected = list(dict.fromkeys(valid_field(x) for x in names.values() if x in readable))
    found = {}
    for offset in range(0, len(contact_ids), 50):
        rows = await sf.query_all(f"SELECT Id, {', '.join(selected)} FROM Contact WHERE Id IN {soql_in(contact_ids[offset:offset+50])}", 100)
        found.update({row["Id"]: row for row in rows})

    account_context = {}
    account_ids = sorted({str(row.get(names["account"])) for row in found.values() if row.get(names["account"])})
    if account_ids:
        try:
            account_describe = await sf.describe("Account")
            account_readable = {field["name"] for field in account_describe.get("fields", [])}
            account_select = ["Id"] + [name for name in ["Name", "Industry"] if name in account_readable]
            for offset in range(0, len(account_ids), 100):
                rows = await sf.query_all(
                    "SELECT " + ", ".join(account_select) + " FROM Account WHERE Id IN " + soql_in(account_ids[offset:offset+100]),
                    100,
                )
                account_context.update({
                    row["Id"]: {
                        "account_name": row.get("Name"),
                        "account_industry": row.get("Industry"),
                    }
                    for row in rows
                })
        except Exception:
            # Account labels improve personalization but do not alter eligibility.
            account_context = {}

    engaged_ids = set()
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).date().isoformat()
    literal_ids = soql_in(contact_ids)
    tasks = await sf.query_all(f"SELECT Id, WhoId, ActivityDate, CreatedDate FROM Task WHERE WhoId IN {literal_ids} AND ActivityDate >= {cutoff}", 5000)
    engaged_ids.update(str(row["WhoId"]) for row in tasks if row.get("WhoId"))
    try:
        emails = await sf.query_all(f"SELECT Id, RelationId, MessageDate FROM EmailMessage WHERE RelationId IN {literal_ids} AND MessageDate >= {cutoff}", 5000)
        engaged_ids.update(str(row["RelationId"]) for row in emails if row.get("RelationId"))
    except RuntimeError:
        # EmailMessage may be unavailable to a profile; Task activity is still checked.
        pass

    eligible, excluded = [], []
    for contact_id in contact_ids:
        row = found.get(contact_id)
        if row is None:
            excluded.append({"id":contact_id,"name":"Unavailable contact","reasons":["Contact is not visible to this Salesforce user."]})
            continue
        email = str(row.get(names["email"]) or "").strip()
        mobile = str(row.get(names["mobile"]) or "").strip()
        reasons = []
        if channel == "EMAIL":
            if not is_valid_email(email):
                reasons.append("Missing or invalid email address.")
            if row.get(names["optout"]) is not False:
                reasons.append("Email opt-out is true or could not be verified.")
        else:
            if not mobile:
                reasons.append("Missing mobile phone number.")
            if row.get(names["dnc"]) is not False:
                reasons.append("Do Not Call is true or could not be verified.")
        if contact_id in engaged_ids:
            reasons.append(f"Contact has logged Salesforce activity within the last {days} days.")
        item = {
            "salesforce_contact_id":contact_id,"salesforce_account_id":row.get(names["account"]),
            "first_name":row.get(names["first"]),"last_name":row.get(names["last"]),
            "name":row.get(names["name"]),"email":email or None,"phone":row.get(names["phone"]),
            "mobile_phone":mobile or None,
            "account_name": (account_context.get(str(row.get(names["account"]))) or {}).get("account_name"),
            "account_industry": (account_context.get(str(row.get(names["account"]))) or {}).get("account_industry"),
        }
        if reasons:
            excluded.append({"id":contact_id,"name":row.get(names["name"]) or "Unnamed contact","reasons":reasons})
        else:
            eligible.append(item)
    return eligible, excluded
