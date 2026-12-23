from urllib.parse import parse_qs, urlparse

from app.config import settings
from app.salesforce import authorization_url, make_pkce


def test_authorization_url_matches_original_nextjs_oauth_contract(monkeypatch):
    monkeypatch.setattr(settings, "salesforce_login_url", "https://compunneldigital.my.salesforce.com")
    monkeypatch.setattr(settings, "salesforce_client_id", "test-consumer-key")
    monkeypatch.setattr(settings, "salesforce_redirect_uri", "http://localhost:8000/auth/salesforce/callback")
    monkeypatch.setattr(settings, "salesforce_scopes", "api refresh_token")

    verifier, challenge = make_pkce()
    url = authorization_url("test-state", challenge)
    parsed = urlparse(url)
    query = parse_qs(parsed.query)

    assert parsed.scheme == "https"
    assert parsed.netloc == "compunneldigital.my.salesforce.com"
    assert parsed.path == "/services/oauth2/authorize"
    assert query["response_type"] == ["code"]
    assert query["client_id"] == ["test-consumer-key"]
    assert query["redirect_uri"] == ["http://localhost:8000/auth/salesforce/callback"]
    assert query["scope"] == ["api refresh_token"]
    assert query["state"] == ["test-state"]
    assert query["code_challenge"] == [challenge]
    assert query["code_challenge_method"] == ["S256"]
    assert verifier


def test_pkce_challenge_is_sha256_base64url():
    import base64
    import hashlib

    verifier, challenge = make_pkce()
    expected = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    assert challenge == expected
