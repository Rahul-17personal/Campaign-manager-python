import base64
import hashlib
import re
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode, urljoin, urlparse
import httpx
from sqlalchemy.orm import Session
from app.config import settings
from app.models import User
from app.security import decrypt_token, encrypt_token

FIELD_RE = r"^[A-Za-z][A-Za-z0-9_]*(?:__c)?$"

def valid_field(name: str) -> str:
    if not re.fullmatch(FIELD_RE, name):
        raise ValueError("Unsafe Salesforce field API name.")
    return name

def soql_literal(value: str) -> str:
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"

def soql_in(values: list[str]) -> str:
    return "(" + ",".join(soql_literal(v) for v in values) + ")"

def make_pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    return verifier, challenge

def authorization_url(state: str, challenge: str) -> str:
    params = {"response_type":"code","client_id":settings.salesforce_client_id,
        "redirect_uri":settings.salesforce_redirect_uri,"scope":settings.salesforce_scopes,
        "state":state,"code_challenge":challenge,"code_challenge_method":"S256"}
    return settings.salesforce_login_url.rstrip("/") + "/services/oauth2/authorize?" + urlencode(params)

async def exchange_code(code: str, verifier: str) -> dict:
    data = {"grant_type":"authorization_code","code":code,"client_id":settings.salesforce_client_id,
        "redirect_uri":settings.salesforce_redirect_uri,"code_verifier":verifier}
    if settings.salesforce_client_secret:
        data["client_secret"] = settings.salesforce_client_secret
    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.post(settings.salesforce_login_url.rstrip("/") + "/services/oauth2/token", data=data)
        response.raise_for_status()
        return response.json()

class SalesforceClient:
    def __init__(self, user: User, db: Session):
        self.user, self.db = user, db
        self.instance_url = user.instance_url.rstrip("/")
        self.access_token = decrypt_token(user.access_token_enc) or ""

    async def request(self, method: str, path: str, **kwargs):
        url = urljoin(self.instance_url + "/", path.lstrip("/"))
        if urlparse(url).netloc != urlparse(self.instance_url).netloc:
            raise ValueError("Salesforce request URL escaped the authenticated org.")
        headers = dict(kwargs.pop("headers", {}))
        async with httpx.AsyncClient(timeout=45) as client:
            response = await client.request(method, url, headers={"Authorization":f"Bearer {self.access_token}", **headers}, **kwargs)
            if response.status_code == 401:
                await self.refresh()
                response = await client.request(method, url, headers={"Authorization":f"Bearer {self.access_token}", **headers}, **kwargs)
        if response.status_code >= 400:
            try: detail = response.json()
            except ValueError: detail = response.text[:1000]
            raise RuntimeError(f"Salesforce API {response.status_code}: {detail}")
        return None if response.status_code == 204 else response.json()

    async def refresh(self):
        token = decrypt_token(self.user.refresh_token_enc)
        if not token:
            raise RuntimeError("Salesforce session expired. Sign in again.")
        data = {"grant_type":"refresh_token","refresh_token":token,"client_id":settings.salesforce_client_id}
        if settings.salesforce_client_secret:
            data["client_secret"] = settings.salesforce_client_secret
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.post(settings.salesforce_login_url.rstrip("/") + "/services/oauth2/token", data=data)
            response.raise_for_status()
            tokens = response.json()
        self.access_token = tokens["access_token"]
        self.user.access_token_enc = encrypt_token(self.access_token)
        if tokens.get("refresh_token"):
            self.user.refresh_token_enc = encrypt_token(tokens["refresh_token"])
        self.db.commit()

    async def query(self, soql: str) -> dict:
        return await self.request("GET", f"/services/data/{settings.salesforce_api_version}/query", params={"q":soql})

    async def query_all(self, soql: str, max_records: int = 5000) -> list[dict]:
        page = await self.query(soql)
        records = list(page.get("records", []))
        next_url = page.get("nextRecordsUrl")
        while next_url and len(records) < max_records:
            page = await self.request("GET", next_url)
            records.extend(page.get("records", []))
            next_url = page.get("nextRecordsUrl")
        return records[:max_records]

    async def describe(self, object_name: str) -> dict:
        valid_field(object_name)
        return await self.request("GET", f"/services/data/{settings.salesforce_api_version}/sobjects/{object_name}/describe")

    async def create(self, object_name: str, values: dict) -> dict:
        valid_field(object_name)
        return await self.request("POST", f"/services/data/{settings.salesforce_api_version}/sobjects/{object_name}", json=values)

    async def composite_create(self, object_name: str, records: list[dict]) -> list[dict]:
        valid_field(object_name)
        body = {"allOrNone":False,"records":[{"attributes":{"type":object_name},**r} for r in records]}
        return await self.request("POST", f"/services/data/{settings.salesforce_api_version}/composite/sobjects", json=body)

async def login_user(db: Session, tokens: dict) -> User:
    identity_url = tokens.get("id")
    if not identity_url:
        raise RuntimeError("Salesforce OAuth response did not include an identity URL.")
    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.get(identity_url, headers={"Authorization":f"Bearer {tokens['access_token']}"})
        response.raise_for_status()
        identity = response.json()
    sf_id = identity.get("user_id") or identity.get("userId")
    if not sf_id:
        raise RuntimeError("Could not read Salesforce user ID from identity response.")
    user = db.query(User).filter_by(salesforce_user_id=sf_id).one_or_none()
    if user is None:
        user = User(salesforce_user_id=sf_id, instance_url=tokens["instance_url"])
        db.add(user)
    user.salesforce_org_id = identity.get("organization_id") or identity.get("organizationId")
    user.username = identity.get("username")
    user.display_name = identity.get("display_name") or identity.get("displayName") or identity.get("username")
    user.instance_url = tokens["instance_url"]
    user.access_token_enc = encrypt_token(tokens["access_token"])
    user.refresh_token_enc = encrypt_token(tokens.get("refresh_token"))
    expires = tokens.get("expires_in")
    user.token_expiry = datetime.now(timezone.utc) + timedelta(seconds=int(expires)) if expires else None
    db.commit()
    db.refresh(user)
    return user
