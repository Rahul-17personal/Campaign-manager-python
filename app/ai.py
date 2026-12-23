import json
import re
from anthropic import AsyncAnthropic
from app.config import settings

SYSTEM_PROMPT = """
Extract sales campaign filters from the user's plain-language request.
Return JSON only with exactly these keys:
team (string), campaignType (string), countries (array of strings),
states (array of strings), timeZones (array of strings),
hqRegions (array of strings), industries (array of strings), industryGroups (array of strings), lookbackDays (integer).
Use empty strings and empty arrays for unspecified values. Default lookbackDays to 90.
Do not generate SOQL, SQL, code, or explanations. Never invent field values.
"""

def _strings(value, key: str) -> list[str]:
    if not isinstance(value, list):
        raise ValueError(key + " must be an array.")
    cleaned = []
    for item in value:
        if not isinstance(item, str):
            raise ValueError(key + " must contain only text values.")
        item = item.strip()
        if item and item not in cleaned:
            cleaned.append(item[:120])
    return cleaned[:100]

async def parse_campaign_prompt(prompt: str) -> dict:
    if not settings.anthropic_api_key.strip():
        raise RuntimeError("AI prompt parsing is not configured. Set ANTHROPIC_API_KEY or use manual filters.")
    prompt = prompt.strip()
    if not prompt or len(prompt) > 8000:
        raise ValueError("Campaign prompt must contain between 1 and 8,000 characters.")
    client = AsyncAnthropic(api_key=settings.anthropic_api_key)
    response = await client.messages.create(
        model=settings.anthropic_model,
        max_tokens=700,
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": prompt}],
    )
    text = next((block.text for block in response.content if getattr(block, "type", None) == "text"), "")
    text = text.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise RuntimeError("Claude did not return valid campaign filter JSON.") from exc
    if not isinstance(parsed, dict):
        raise RuntimeError("Claude response must be a JSON object.")
    lookback = parsed.get("lookbackDays", 90)
    if not isinstance(lookback, int) or lookback < 1 or lookback > 3650:
        lookback = 90
    for key in ["team", "campaignType"]:
        if not isinstance(parsed.get(key, ""), str):
            parsed[key] = ""
        parsed[key] = parsed.get(key, "").strip()[:120]
    return {
        "team": parsed["team"],
        "campaignType": parsed["campaignType"],
        "countries": _strings(parsed.get("countries", []), "countries"),
        "states": _strings(parsed.get("states", []), "states"),
        "timeZones": _strings(parsed.get("timeZones", []), "timeZones"),
        "hqRegions": _strings(parsed.get("hqRegions", []), "hqRegions"),
        "industries": _strings(parsed.get("industries", []), "industries"),
        "industryGroups": _strings(parsed.get("industryGroups", []), "industryGroups"),
        "lookbackDays": lookback,
    }


async def generate_campaign_email_draft(prompt: str, campaign_name: str, industries: list[str]) -> dict:
    """
    Generate an email draft using Claude when configured.
    Without an API key, return a safe editable starter that uses merge fields.
    """
    clean_prompt = (prompt or "").strip()[:4000]
    industry_context = ", ".join(sorted({item.strip() for item in industries if item and item.strip()}))
    fallback_subject = "An idea for {{accountName}}"
    fallback_html = (
        "<p>Hi {{firstName}},</p>"
        "<p>I’m reaching out because I thought it could be useful to connect with "
        "<strong>{{accountName}}</strong>.</p>"
        "<p>Would you be open to a brief conversation next week?</p>"
        "<p>Best regards,<br>{{senderName}}</p>"
    )
    if not settings.anthropic_api_key.strip():
        return {
            "subject": fallback_subject,
            "html": fallback_html,
            "source": "industry-template",
            "message": "Starter draft loaded. Add ANTHROPIC_API_KEY to enable AI-generated copy.",
        }

    client = AsyncAnthropic(api_key=settings.anthropic_api_key)
    system = (
        "You are an enterprise B2B outreach copywriter. Return valid JSON only with exactly "
        "two string keys: subject and html. Write concise, professional, truthful copy. "
        "Do not invent product capabilities, customer facts, statistics, prior relationships, "
        "or commitments. Use only these merge fields where useful: {{firstName}}, {{lastName}}, "
        "{{fullName}}, {{email}}, {{accountName}}, {{industry}}, {{campaignName}}, {{senderName}}. "
        "Keep HTML email-safe and use simple p, strong, em, ul, li and a tags. No scripts or styles."
    )
    user_message = (
        "Campaign: " + campaign_name + "\n"
        "Known account industries in this audience: " + (industry_context or "not specified") + "\n"
        "Instructions: " + (clean_prompt or "Create a concise introductory email and request a short discovery conversation.")
    )
    response = await client.messages.create(
        model=settings.anthropic_model,
        max_tokens=1200,
        system=system,
        messages=[{"role": "user", "content": user_message}],
    )
    raw = next((item.text for item in response.content if getattr(item, "type", None) == "text"), "").strip()
    if raw.startswith("```"):
        parts = raw.splitlines()
        if parts and parts[0].startswith("```"):
            parts = parts[1:]
        if parts and parts[-1].strip() == "```":
            parts = parts[:-1]
        raw = "\n".join(parts).strip()
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RuntimeError("Claude did not return a valid email draft. Please retry or edit the starter draft.") from exc
    subject = parsed.get("subject")
    html = parsed.get("html")
    if not isinstance(subject, str) or not subject.strip() or not isinstance(html, str) or not html.strip():
        raise RuntimeError("Claude returned an incomplete email draft.")
    return {"subject": subject.strip()[:255], "html": html.strip()[:50000], "source": "claude", "message": "Draft generated with Claude."}
