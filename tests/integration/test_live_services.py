import asyncio
import base64
import hashlib
import hmac
import json
import os
import time
import pytest
import httpx
from types import SimpleNamespace

pytestmark = pytest.mark.integration

def enabled():
    return os.getenv("RUN_LIVE_INTEGRATION_TESTS", "0").lower() in {"1", "true", "yes"}

def require_values(*names):
    missing = [name for name in names if not os.getenv(name)]
    if missing:
        pytest.skip("Missing live integration configuration: " + ", ".join(missing))

def test_live_salesforce_rest_read():
    if not enabled():
        pytest.skip("Set RUN_LIVE_INTEGRATION_TESTS=1 to run external connection checks.")
    require_values("LIVE_SF_ACCESS_TOKEN", "LIVE_SF_INSTANCE_URL")
    from app.config import settings
    from app.salesforce import SalesforceClient
    from app.security import encrypt_token

    user = SimpleNamespace(
        instance_url=os.environ["LIVE_SF_INSTANCE_URL"],
        access_token_enc=encrypt_token(os.environ["LIVE_SF_ACCESS_TOKEN"]),
        refresh_token_enc=None,
    )
    client = SalesforceClient(user, None)
    result = asyncio.run(client.request("GET", f"/services/data/{settings.salesforce_api_version}/limits"))
    assert isinstance(result, dict)
    assert result, "Salesforce limits response should contain API usage data."

def test_live_power_automate_outlook_connection():
    if not enabled():
        pytest.skip("Set RUN_LIVE_INTEGRATION_TESTS=1 to run external connection checks.")
    require_values("POWER_AUTOMATE_FLOW_URL", "POWER_AUTOMATE_SHARED_SECRET")
    from app.integrations import verify_power_automate
    result = asyncio.run(verify_power_automate())
    assert result["sender_email"]
    assert "@" in result["sender_email"]

def test_live_reply_io_identity():
    if not enabled():
        pytest.skip("Set RUN_LIVE_INTEGRATION_TESTS=1 to run external connection checks.")
    require_values("REPLY_IO_API_KEY")
    from app.integrations import ReplyClient
    result = asyncio.run(ReplyClient().verify())
    assert isinstance(result, dict)

def test_live_orum_webhook_authenticated_probe():
    if not enabled():
        pytest.skip("Set RUN_LIVE_INTEGRATION_TESTS=1 to run external connection checks.")
    require_values("LIVE_ORUM_WEBHOOK_URL", "ORUM_WEBHOOK_SIGNING_KEY")
    raw = json.dumps({"event": "campaign-manager-health-check"}).encode("utf-8")
    timestamp = str(int(time.time()))
    digest = hmac.new(
        os.environ["ORUM_WEBHOOK_SIGNING_KEY"].encode("utf-8"),
        timestamp.encode("utf-8") + b"." + raw,
        hashlib.sha256,
    ).digest()
    signature = "t=" + timestamp + ",s=" + base64.b64encode(digest).decode("ascii")
    response = httpx.post(
        os.environ["LIVE_ORUM_WEBHOOK_URL"],
        content=raw,
        headers={"Content-Type": "application/json", "x-webhook-signature": signature},
        timeout=30,
    )
    response.raise_for_status()
    data = response.json()
    assert data.get("received") is True
    assert data.get("ignored") is True
