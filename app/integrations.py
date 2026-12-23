import base64
import hashlib
import hmac
import time
from urllib.parse import urlparse
import httpx
from app.config import settings

async def send_power_automate(payload: dict) -> dict:
    url, secret = settings.power_automate_flow_url.strip(), settings.power_automate_shared_secret.strip()
    if not url or not secret:
        raise RuntimeError("Configure POWER_AUTOMATE_FLOW_URL and POWER_AUTOMATE_SHARED_SECRET before sending.")
    parsed = urlparse(url)
    if parsed.scheme != "https" or not (parsed.hostname or "").endswith((".logic.azure.com", ".api.powerplatform.com")) or "sig" not in parsed.query:
        raise RuntimeError("Power Automate URL must be the signed HTTPS HTTP-trigger URL from the flow.")
    async with httpx.AsyncClient(timeout=120) as client:
        response = await client.post(url, headers={"Content-Type":"application/json","x-campaign-manager-secret":secret}, json=payload)
    response.raise_for_status()
    data = response.json()
    if data.get("success") is not True:
        raise RuntimeError(data.get("error") or data.get("message") or "Power Automate did not confirm the action.")
    return data

async def verify_power_automate() -> dict:
    result = await send_power_automate({"action": "verify"})
    if result.get("connected") is not True:
        raise RuntimeError("Power Automate did not confirm an active Outlook connection.")
    sender = result.get("senderEmail")
    if not isinstance(sender, str) or "@" not in sender:
        raise RuntimeError("Power Automate verification did not return a valid senderEmail.")
    return {"sender_email": sender, "display_name": result.get("displayName") or sender}

class ReplyClient:
    def __init__(self):
        self.base = settings.reply_io_api_base_url.rstrip("/")
        self.key = settings.reply_io_api_key.strip()
        if not self.key:
            raise RuntimeError("REPLY_IO_API_KEY is not configured.")
    async def request(self, method: str, path: str, **kwargs):
        async with httpx.AsyncClient(timeout=45) as client:
            response = await client.request(method, self.base + "/v3/" + path.lstrip("/"),
                headers={"Authorization":f"Bearer {self.key}","Accept":"application/json"}, **kwargs)
        if response.status_code == 429:
            raise RuntimeError("Reply.io rate limit reached. Retry after " + response.headers.get("Retry-After","the provider reset window") + ".")
        response.raise_for_status()
        return response.json() if response.content else {}
    async def verify(self):
        return await self.request("GET", "whoami")
    async def email_activity(self, date_from: str, date_to: str, top: int = 100, skip: int = 0):
        return await self.request("POST","reporting/emails",params={"top":top,"skip":skip},
            json={"filters":{"from":date_from,"to":date_to,"includeOutOfSequence":True}})

def verify_orum_signature(raw_body: bytes, header: str | None, secret: str, now_ms: int | None = None, tolerance_ms: int = 300000) -> bool:
    if not header or not secret:
        return False
    parts = dict(part.split("=",1) for part in header.split(",") if "=" in part)
    timestamp, signature = parts.get("t"), parts.get("s")
    if not timestamp or not signature or not timestamp.isdigit():
        return False
    stamp = int(timestamp)
    stamp_ms = stamp * 1000 if stamp < 1_000_000_000_000 else stamp
    if abs((now_ms or int(time.time()*1000))-stamp_ms) > tolerance_ms:
        return False
    expected = hmac.new(secret.encode(), timestamp.encode()+b"."+raw_body, hashlib.sha256).digest()
    try: supplied = base64.b64decode(signature, validate=True)
    except ValueError: return False
    return hmac.compare_digest(expected,supplied)

def verify_reply_webhook(raw_body: bytes, supplied: str | None) -> bool:
    secret = settings.reply_io_webhook_secret
    if not secret or not supplied:
        return False
    expected = hmac.new(secret.encode(),raw_body,hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected,supplied.removeprefix("sha256="))
