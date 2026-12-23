from app.salesforce import SalesforceClient, soql_literal

async def log_outlook_email_task(sf: SalesforceClient, campaign, contact: dict, subject: str, sender_email: str, sent_at: str, activity_key: str | None = None) -> tuple[str | None, str | None]:
    marker = "[CM-OUTLOOK:" + (activity_key or (campaign.id + ":" + contact["salesforce_contact_id"])) + "]"
    task_subject = (marker + " " + campaign.name)[:255]
    described = await sf.describe("Task")
    fields = {item["name"]: item for item in described.get("fields", [])}
    required = [name for name in ["Subject", "WhoId", "Status"] if not fields.get(name, {}).get("createable")]
    if required:
        raise RuntimeError("Salesforce Task creation permission is missing: " + ", ".join(required))
    completed = next((item["value"] for item in fields["Status"].get("picklistValues", []) if item.get("active") and item["value"].lower() == "completed"), None)
    if not completed:
        raise RuntimeError("Salesforce Task Status must include an active Completed value.")

    # A deterministic Subject marker lets a retry reuse a Task if Salesforce
    # created it but the response was lost by the network.
    try:
        existing = await sf.query_all(
            "SELECT Id, Subject FROM Task WHERE WhoId = " + soql_literal(contact["salesforce_contact_id"]) +
            " AND Subject = " + soql_literal(task_subject) + " ORDER BY CreatedDate DESC LIMIT 5",
            5,
        )
        if existing:
            return existing[0].get("Id"), "reused"
    except Exception:
        pass

    values = {
        "Subject": task_subject,
        "WhoId": contact["salesforce_contact_id"],
        "Status": completed,
        "ActivityDate": sent_at[:10],
    }
    email_type = next((item["value"] for item in fields.get("Type", {}).get("picklistValues", []) if item.get("active") and item["value"].lower() == "email"), None)
    if fields.get("Type", {}).get("createable") and email_type:
        values["Type"] = email_type
    if fields.get("OwnerId", {}).get("createable") and campaign.owner_salesforce_user_id:
        values["OwnerId"] = campaign.owner_salesforce_user_id
    if fields.get("WhatId", {}).get("createable") and contact.get("salesforce_account_id") and "Account" in fields["WhatId"].get("referenceTo", []):
        values["WhatId"] = contact["salesforce_account_id"]
    description = "\n".join([
        "Email sent using Campaign Manager via Power Automate and Outlook.",
        "Campaign: " + campaign.name,
        "To: " + str(contact.get("email") or ""),
        "From: " + sender_email,
        "Subject: " + subject,
        "Sent at: " + sent_at,
        "Campaign Manager reference: " + marker,
    ])
    if fields.get("Description", {}).get("createable"):
        values["Description"] = description[:fields["Description"].get("length") or 32000]
    created = await sf.create("Task", values)
    if not created or not created.get("id"):
        raise RuntimeError("Salesforce did not confirm the Outlook email Task.")
    return created["id"], "created"
