import asyncio
from types import SimpleNamespace

from fastapi import HTTPException

from app import routes


ACCOUNT_ID = "001000000000001"
CONTACTS = [
    {
        "Id": "003000000000001",
        "AccountId": ACCOUNT_ID,
        "Name": "Alpha Contact",
        "FirstName": "Alpha",
        "LastName": "Contact",
        "Title": "Operations Director",
        "Email": "alpha@example.com",
        "Phone": "111",
        "MobilePhone": "111",
        "HasOptedOutOfEmail": False,
        "DoNotCall": False,
        "Account": {"Name": "Example Account", "Industry": "Technology"},
    },
    {
        "Id": "003000000000002",
        "AccountId": ACCOUNT_ID,
        "Name": "O'Reilly Contact",
        "FirstName": "O'Reilly",
        "LastName": "Contact",
        "Title": "Sales Manager",
        "Email": "oreilly@example.com",
        "Phone": "222",
        "MobilePhone": "222",
        "HasOptedOutOfEmail": False,
        "DoNotCall": False,
        "Account": {"Name": "Example Account", "Industry": "Technology"},
    },
    {
        "Id": "003000000000003",
        "AccountId": ACCOUNT_ID,
        "Name": "Zulu Contact",
        "FirstName": "Zulu",
        "LastName": "Contact",
        "Title": "IT Director",
        "Email": "zulu@example.com",
        "Phone": "333",
        "MobilePhone": "333",
        "HasOptedOutOfEmail": False,
        "DoNotCall": False,
        "Account": {"Name": "Example Account", "Industry": "Technology"},
    },
]


class FakeSalesforceClient:
    def __init__(self):
        self.queries = []

    async def describe(self, object_name):
        if object_name == "Contact":
            names = [
                "Name", "AccountId", "FirstName", "LastName", "Title", "Email", "Phone",
                "MobilePhone", "HasOptedOutOfEmail", "DoNotCall",
            ]
        else:
            names = [
                "Name", "Industry", "Country__c", "State__c",
                "Time_zone__c", "Account_HQ_Region_c__c",
            ]
        return {"fields": [{"name": name} for name in names]}

    async def query(self, soql):
        self.queries.append(soql)
        if soql.startswith("SELECT Id FROM Account WHERE Id IN"):
            return {"records": [{"Id": ACCOUNT_ID}], "totalSize": 1}
        if "SELECT COUNT(Id) totalContacts" in soql:
            return {"records": [{"totalContacts": len(CONTACTS)}], "totalSize": 1}
        if "Name >" in soql:
            return {"records": CONTACTS[2:], "totalSize": 1}
        return {"records": CONTACTS, "totalSize": len(CONTACTS)}


def test_selected_account_contact_search_works_and_paginates(monkeypatch):
    sf = FakeSalesforceClient()
    user = SimpleNamespace(id=37)

    monkeypatch.setattr(routes, "require_user", lambda request, db: user)
    monkeypatch.setattr(routes, "SalesforceClient", lambda current_user, db: sf)

    async def no_engagement(client, contact_ids, lookback_days):
        return {}

    monkeypatch.setattr(routes, "calculate_engagement", no_engagement)

    async def scenario():
        first_page = await routes.contacts_search(
            request=object(),
            account_ids=ACCOUNT_ID,
            lookback_days=90,
            limit=2,
            next_records_url="",
            db=object(),
        )
        second_page = await routes.contacts_search(
            request=object(),
            account_ids="",
            lookback_days=90,
            limit=2,
            next_records_url=first_page["next_records_url"],
            db=object(),
        )
        return first_page, second_page

    first_page, second_page = asyncio.run(scenario())

    contact_queries = [query for query in sf.queries if "FROM Contact" in query]
    assert any("SELECT Id FROM Account WHERE Id IN ('" + ACCOUNT_ID + "')" in query for query in sf.queries)
    assert "AccountId IN ('" + ACCOUNT_ID + "')" in contact_queries[0]
    assert "AccountId IN ('" + ACCOUNT_ID + "')" in contact_queries[1]
    assert "ORDER BY Name, Id LIMIT 3" in contact_queries[1]
    assert first_page["total_size"] == 3
    assert [item["name"] for item in first_page["records"]] == ["Alpha Contact", "O'Reilly Contact"]
    assert [item["title"] for item in first_page["records"]] == ["Operations Director", "Sales Manager"]
    assert first_page["next_records_url"].startswith(routes.CONTACT_SEARCH_CURSOR_PREFIX)
    assert second_page["total_size"] == 3
    assert [item["name"] for item in second_page["records"]] == ["Zulu Contact"]
    assert second_page["next_records_url"] is None
    assert "Name > 'O\\'Reilly Contact'" in contact_queries[-1]


def test_contact_search_cursor_cannot_be_reused_by_another_user(monkeypatch):
    token = routes._encode_contact_search_cursor(
        37,
        {
            "user_id": "37",
            "account_ids": [ACCOUNT_ID],
            "search": "",
            "lookback_days": 90,
            "total_size": 1,
            "after_name": "Alpha Contact",
            "after_id": "003000000000001",
            "expires_at": 9999999999,
        },
    )

    try:
        routes._decode_contact_search_cursor(token, 38)
        assert False, "A cursor must not be reusable by a different Salesforce user."
    except HTTPException as exc:
        assert exc.status_code == 400
