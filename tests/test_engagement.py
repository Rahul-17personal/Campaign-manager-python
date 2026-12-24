from app.engagement import calculate_engagement


class FakeEngagementSalesforceClient:
    def __init__(self):
        self.queries = []

    async def query_all(self, soql, max_records=5000):
        self.queries.append(soql)
        if "FROM Task" in soql:
            assert "Subject" not in soql
            assert "TaskSubtype" in soql
            return [
                {"Id": "00T000000000001", "WhoId": "003000000000001", "TaskSubtype": "Email",
                 "ActivityDate": "2026-12-10", "CreatedDate": "2026-12-10T10:00:00.000Z"},
                {"Id": "00T000000000002", "WhoId": "003000000000002", "TaskSubtype": "Call",
                 "ActivityDate": "2026-12-11", "CreatedDate": "2026-12-11T10:00:00.000Z"},
                {"Id": "00T000000000003", "WhoId": "003000000000003", "TaskSubtype": "Task",
                 "ActivityDate": "2026-12-12", "CreatedDate": "2026-12-12T10:00:00.000Z"},
            ]
        if "FROM EmailMessageRelation" in soql:
            return [{"Id": "00X000000000001", "EmailMessageId": "00X000000000001",
                     "RelationId": "003000000000003"}]
        if "FROM EmailMessage" in soql:
            return [{"Id": "00X000000000001", "MessageDate": "2026-12-13T10:00:00.000Z",
                     "CreatedDate": "2026-12-13T10:00:00.000Z"}]
        raise AssertionError("Unexpected Salesforce SOQL: " + soql)


def test_contact_search_engagement_uses_original_salesforce_query_shape():
    import asyncio

    async def scenario():
        client = FakeEngagementSalesforceClient()
        result = await calculate_engagement(
            client,
            ["003000000000001", "003000000000002", "003000000000003", "003000000000004"],
            lookback_days=90,
        )
        return client, result

    client, result = asyncio.run(scenario())

    assert len(client.queries) == 3
    task_query = next(query for query in client.queries if "FROM Task" in query)
    assert "Subject" not in task_query
    assert "WHERE WhoId IN" in task_query
    assert "CreatedDate >=" in task_query

    assert result["003000000000001"]["email_engaged"] is True
    assert result["003000000000002"]["call_engaged"] is True
    assert result["003000000000003"]["task_engaged"] is True
    assert result["003000000000003"]["email_engaged"] is True
    assert result["003000000000004"]["email_engaged"] is False
    assert result["003000000000004"]["call_engaged"] is False
    assert result["003000000000004"]["task_engaged"] is False
