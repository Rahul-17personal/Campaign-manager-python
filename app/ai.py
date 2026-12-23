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
