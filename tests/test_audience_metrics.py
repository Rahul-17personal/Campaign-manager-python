import asyncio

from app import audience_metrics


class FakeSalesforceClient:
    async def query(self, soql):
        return {
            "records": [
                {"Id": "003000000000001", "AccountId": "001000000000001"},
                {"Id": "003000000000002", "AccountId": "001000000000001"},
                {"Id": "003000000000003", "AccountId": "001000000000001"},
                {"Id": "003000000000004", "AccountId": "001000000000002"},
            ],
            "nextRecordsUrl": None,
        }

    async def request(self, method, url):
        raise AssertionError("The test Contact query should fit in one page.")

    async def query_all(self, soql, max_records=5000):
        if "FROM Task" in soql:
            # Match the three aggregate TaskSubtype queries used by the original app.
            # The audience metrics query must not add a Subject predicate.
            assert "Subject" not in soql
            assert "GROUP BY WhoId" in soql
            if "TaskSubtype = 'Email'" in soql:
                return [{"WhoId": "003000000000001"}]
            if "TaskSubtype = 'Call'" in soql:
                return [{"WhoId": "003000000000003"}]
            if "(TaskSubtype = null OR TaskSubtype NOT IN ('Email', 'Call'))" in soql:
                return [{"WhoId": "003000000000002"}]
            raise AssertionError("Unexpected Task SOQL: " + soql)
        if "FROM EmailMessageRelation" in soql:
            assert "Subject" not in soql
            return [{"RelationId": "003000000000001"}]
        raise AssertionError("Unexpected SOQL: " + soql)


class FakeUser:
    id = 77
    instance_url = "https://example.my.salesforce.com"
    access_token_enc = "encrypted-token"


class FakeStore:
    jobs = {}


class FakeQuery:
    def __init__(self, model):
        self.model = model
        self.filters = {}

    def filter_by(self, **kwargs):
        self.filters = kwargs
        return self

    def one_or_none(self):
        if self.model.__name__ == "User":
            return FakeUser() if self.filters.get("id") == 77 else None
        job = FakeStore.jobs.get(self.filters.get("id"))
        if job is None or job.user_id != self.filters.get("user_id"):
            return None
        return job


class FakeDatabaseSession:
    def query(self, model):
        return FakeQuery(model)

    def add(self, item):
        FakeStore.jobs[item.id] = item

    def commit(self):
        pass

    def rollback(self):
        pass

    def close(self):
        pass


def test_account_metrics_are_calculated_per_account_and_scoped_to_user(monkeypatch):
    client = FakeSalesforceClient()
    monkeypatch.setattr(audience_metrics, "SessionLocal", FakeDatabaseSession)
    monkeypatch.setattr(audience_metrics, "SalesforceClient", lambda user, db: client)
    FakeStore.jobs.clear()

    async def scenario():
        job_id = audience_metrics.start_audience_metrics_job(
            user_id=77,
            contact_soql="SELECT Id, AccountId FROM Contact",
            total_contacts=4,
            lookback_days=90,
        )
        # A fresh database session can see the queued job before the worker runs.
        queued_snapshot = audience_metrics.get_audience_metrics_job(job_id, 77)
        await audience_metrics._TASKS[job_id]
        return (
            queued_snapshot,
            audience_metrics.get_audience_metrics_job(job_id, 77),
            audience_metrics.get_audience_metrics_job(job_id, 78),
        )

    queued_snapshot, snapshot, other_user_snapshot = asyncio.run(scenario())

    assert queued_snapshot is not None
    assert queued_snapshot["status"] == "queued"
    assert snapshot is not None
    assert snapshot["status"] == "completed"
    assert snapshot["processed_contacts"] == 4
    assert snapshot["summary"]["total_contacts"] == 4
    assert snapshot["summary"]["engaged"] == 3
    assert snapshot["summary"]["not_engaged"] == 1
    assert snapshot["summary"]["email_engaged"] == 1
    assert snapshot["summary"]["call_engaged"] == 1
    assert snapshot["summary"]["task_engaged"] == 1
    assert snapshot["summary"]["by_account"]["001000000000001"] == {
        "total_contacts": 3,
        "engaged_contacts": 3,
        "not_engaged_contacts": 0,
    }
    assert snapshot["summary"]["by_account"]["001000000000002"] == {
        "total_contacts": 1,
        "engaged_contacts": 0,
        "not_engaged_contacts": 1,
    }
    assert other_user_snapshot is None



def test_dashboard_uses_single_full_audience_metrics_updater():
    from pathlib import Path

    source = Path("app/static/app.js").read_text(encoding="utf-8")
    assert source.count("function updateAudienceMetrics()") == 1
    assert "audienceContactTotal !== null" in source


def test_contact_step_stays_hidden_until_next_successfully_loads_contacts():
    from pathlib import Path

    source = Path("app/static/app.js").read_text(encoding="utf-8")
    account_summary = source.split("function accountSummary()", 1)[1].split(
        "function numericRangePass", 1
    )[0]
    assert 'byId("contact-stage").hidden = true' in account_summary
    assert 'byId("contact-stage").hidden = selectedAccountIds.size === 0' not in account_summary

    load_contacts = source.split("async function loadContacts(next = false)", 1)[1].split(
        "async function checkSelectedEligibility", 1
    )[0]
    assert load_contacts.index('const data = await jsonFetch("/api/contacts/search?" + params)') < load_contacts.index(
        "stage.hidden = false"
    )
