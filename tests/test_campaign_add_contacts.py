import asyncio
from types import SimpleNamespace

from app import routes
from app.models import CampaignContact


class FakeQuery:
    def __init__(self, result):
        self.result = result

    def filter_by(self, **kwargs):
        return self

    def one_or_none(self):
        return self.result


class FakeDB:
    def __init__(self, campaign):
        self.campaign = campaign
        self.added = []
        self.committed = False

    def query(self, model):
        return FakeQuery(self.campaign)

    def add(self, item):
        self.added.append(item)

    def commit(self):
        self.committed = True


def _eligible(contact_id, name):
    return {
        "salesforce_contact_id": contact_id,
        "salesforce_account_id": "001000000000001",
        "first_name": name,
        "last_name": "Contact",
        "email": name.lower() + "@example.com",
        "phone": "111",
        "mobile_phone": "111",
        "account_name": "Example Account",
        "account_industry": "Technology",
    }


def test_add_contacts_appends_new_contacts_and_skips_existing(monkeypatch):
    existing_id = "003000000000001"
    new_ids = ["003000000000002", "003000000000003"]
    campaign = SimpleNamespace(
        id="campaign-1",
        user_id=42,
        status="READY",
        cadence=None,
        channel="EMAIL",
        lookback_days=90,
        filters={"country": "India"},
        contacts=[SimpleNamespace(salesforce_contact_id=existing_id)],
    )
    db = FakeDB(campaign)
    user = SimpleNamespace(id=42)

    monkeypatch.setattr(routes, "require_user", lambda request, session: user)
    monkeypatch.setattr(routes, "SalesforceClient", lambda current_user, session: object())

    async def validate_contacts(sf, contact_ids, channel, lookback_days):
        assert contact_ids == new_ids
        assert channel == "EMAIL"
        assert lookback_days == 180
        return ([_eligible(new_ids[0], "New"), _eligible(new_ids[1], "Another")], [])

    monkeypatch.setattr(routes, "validate_contacts", validate_contacts)

    body = routes.CampaignAddContacts(
        contact_ids=[existing_id, *new_ids],
        lookback_days=180,
        filters={"country": "US", "industry": "Technology"},
    )
    result = asyncio.run(
        routes.add_contacts_to_campaign(
            "campaign-1", body, request=object(), db=db
        )
    )

    additions = [item for item in db.added if isinstance(item, CampaignContact)]
    assert result["added_count"] == 2
    assert result["already_present_count"] == 1
    assert result["total_contacts"] == 3
    assert [item.salesforce_contact_id for item in additions] == new_ids
    assert campaign.lookback_days == 180
    assert campaign.filters == {"country": "US", "industry": "Technology"}
    assert db.committed is True


def test_add_contacts_returns_without_revalidating_when_all_are_existing(monkeypatch):
    existing_id = "003000000000001"
    campaign = SimpleNamespace(
        id="campaign-1",
        user_id=42,
        status="READY",
        cadence=None,
        channel="EMAIL",
        lookback_days=90,
        filters={},
        contacts=[SimpleNamespace(salesforce_contact_id=existing_id)],
    )
    db = FakeDB(campaign)
    monkeypatch.setattr(routes, "require_user", lambda request, session: SimpleNamespace(id=42))

    async def should_not_validate(*args, **kwargs):
        raise AssertionError("Existing contacts should not be revalidated or reinserted.")

    monkeypatch.setattr(routes, "validate_contacts", should_not_validate)
    body = routes.CampaignAddContacts(contact_ids=[existing_id])

    result = asyncio.run(
        routes.add_contacts_to_campaign(
            "campaign-1", body, request=object(), db=db
        )
    )

    assert result["added_count"] == 0
    assert result["already_present_count"] == 1
    assert result["total_contacts"] == 1
    assert db.added == []
    assert db.committed is False


def test_add_contacts_cannot_grow_campaign_beyond_50_total(monkeypatch):
    from fastapi import HTTPException

    existing_ids = [f"003{number:012d}" for number in range(50)]
    campaign = SimpleNamespace(
        id="campaign-1",
        user_id=42,
        status="READY",
        cadence=None,
        channel="EMAIL",
        lookback_days=90,
        filters={},
        contacts=[SimpleNamespace(salesforce_contact_id=item) for item in existing_ids],
    )
    db = FakeDB(campaign)
    monkeypatch.setattr(routes, "require_user", lambda request, session: SimpleNamespace(id=42))
    monkeypatch.setattr(routes.settings, "max_campaign_audience_contacts", 50)

    async def should_not_validate(*args, **kwargs):
        raise AssertionError("A full campaign must be rejected before Salesforce validation.")

    monkeypatch.setattr(routes, "validate_contacts", should_not_validate)
    body = routes.CampaignAddContacts(contact_ids=["003999999999999"])

    try:
        asyncio.run(
            routes.add_contacts_to_campaign(
                "campaign-1", body, request=object(), db=db
            )
        )
        assert False, "The campaign audience must not exceed 50 contacts."
    except HTTPException as exc:
        assert exc.status_code == 409
        assert "50" in exc.detail
