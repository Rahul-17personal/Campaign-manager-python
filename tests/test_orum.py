from app.orum_sync import parse_orum_call
from app.integrations import verify_orum_signature
import base64
import hashlib
import hmac

def test_parse_orum_call_disposition():
    payload = {
        "event": "call-disposition-added",
        "CampaignManagerCampaignId": "12345678-1234-1234-1234-123456789abc",
        "SalesforceContactId": "003000000000001AAA",
        "SalesforceAccountId": "001000000000001AAA",
        "disposition": "Connected",
        "call duration": 95,
        "prospect phone number": "+1 212 555 0100",
        "datetime": "2026-12-23T10:30:00Z",
    }
    call = parse_orum_call(payload)
    assert call["contact_id"] == "003000000000001AAA"
    assert call["duration_seconds"] == 95
    assert call["mobile_phone"] == "+1 212 555 0100"
    assert len(call["event_key"]) == 64

def test_orum_signature_checks_timestamp_and_hmac():
    secret = "test-secret"
    timestamp = "1798021800000"
    raw = b'{"event":"call-disposition-added"}'
    digest = hmac.new(secret.encode(), timestamp.encode() + b"." + raw, hashlib.sha256).digest()
    signature = "t=" + timestamp + ",s=" + base64.b64encode(digest).decode()
    assert verify_orum_signature(raw, signature, secret, now_ms=1798021800000)
    assert not verify_orum_signature(raw, signature, "wrong-secret", now_ms=1798021800000)
    assert not verify_orum_signature(raw, signature, secret, now_ms=1798022400001)
