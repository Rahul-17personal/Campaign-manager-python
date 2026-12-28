import asyncio
from types import SimpleNamespace

from app import routes


class FakeSalesforceCampaignClient:
    def __init__(self, user, db):
        self.user = user
        self.db = db
        self.queries = []

    async def describe(self, object_name):
        assert object_name == "Campaign"
        return {
            "fields": [
                {"name": "Id"},
                {"name": "Name"},
                {"name": "Type"},
                {"name": "Status"},
                {"name": "IsActive"},
                {"name": "CreatedDate"},
                {"name": "NumberOfContacts"},
                {"name": "NumberOfLeads"},
                {"name": "NumberSent"},
                {"name": "NumberOfResponses"},
                {"name": "OwnerId", "relationshipName": "Owner"},
                {"name": "CreatedById", "relationshipName": "CreatedBy"},
                {"name": "Campaign_Team__c"},
            ]
        }

    async def query_all(self, soql, limit):
        self.queries.append(soql)
        return [
            {
                "Id": "701000000000001AAA",
                "Name": "Linked Campaign",
                "Type": "Email",
                "Status": "In Progress",
                "CreatedDate": "2026-12-20T10:00:00.000+0000",
                "NumberOfContacts": 12,
                "NumberOfLeads": 2,
                "NumberSent": 10,
                "NumberOfResponses": 3,
                "Campaign_Team__c": "Management",
                "Owner": {"Name": "Campaign Owner"},
                "CreatedBy": {"Name": "Campaign Creator"},
            },
            {
                "Id": "701000000000002AAA",
                "Name": "Native Salesforce Campaign",
                "Type": "Email",
                "Status": "Planned",
                "CreatedDate": "2026-12-19T10:00:00.000+0000",
                "NumberOfContacts": 4,
                "NumberOfLeads": 1,
                "NumberSent": 0,
                "NumberOfResponses": 0,
                "Campaign_Team__c": "ISR",
                "Owner": {"Name": "Another Owner"},
                "CreatedBy": {"Name": "Another Creator"},
            },
        ]


def test_salesforce_campaign_performance_maps_members_owner_and_team(monkeypatch):
    sf = FakeSalesforceCampaignClient(None, None)
    monkeypatch.setattr(routes, "SalesforceClient", lambda user, db: sf)
    monkeypatch.setattr(routes.settings, "sf_campaign_team_field", "Campaign_Team__c")
    user = SimpleNamespace(instance_url="https://example.my.salesforce.com")

    rows, error = asyncio.run(routes._salesforce_campaign_performance(user, object(), None))

    assert error is None
    assert len(rows) == 2
    native = next(item for item in rows if item["name"] == "Native Salesforce Campaign")
    assert native["source"] == "Salesforce"
    assert native["member_count"] == 5
    assert native["contact_count"] == 4
    assert native["lead_count"] == 1
    assert native["team"] == "ISR"
    assert native["owner_name"] == "Another Owner"
    assert native["created_by_name"] == "Another Creator"
    assert native["outcome_primary"] == "0 responses"
    assert native["outcome_secondary"] == "0 sent"
    assert native["salesforce_status"] == "Planned"
    assert native["salesforce_url"].endswith("/701000000000002AAA/view")
    assert "Campaign_Team__c" in sf.queries[0]
    assert "Owner.Name" in sf.queries[0]
    assert "CreatedBy.Name" in sf.queries[0]


def test_campaign_performance_deduplicates_manager_campaigns_synced_to_salesforce(monkeypatch):
    sf = FakeSalesforceCampaignClient(None, None)
    monkeypatch.setattr(routes, "SalesforceClient", lambda user, db: sf)
    monkeypatch.setattr(routes.settings, "sf_campaign_team_field", "Campaign_Team__c")
    user = SimpleNamespace(instance_url="https://example.my.salesforce.com")
    local_row = {
        "id": "local-1",
        "name": "Linked Campaign",
        "salesforce_campaign_id": "701000000000001AAA",
        "created_at": "2026-12-20T10:00:00+00:00",
    }
    report = {"campaigns": [local_row]}

    rows, error = asyncio.run(routes._campaign_performance_rows(user, object(), report, None))

    assert error is None
    assert len(rows) == 2
    linked = next(item for item in rows if item["local_campaign_id"] == "local-1")
    assert linked["source"] == "Campaign Manager"
    assert linked["salesforce_status"] == "In Progress"
    assert sum(1 for item in rows if item["salesforce_campaign_id"] == "701000000000001AAA") == 1
