from fastapi.testclient import TestClient
from app.main import app


def test_health_endpoint():
    with TestClient(app) as client:
        response = client.get("/health")
        assert response.status_code == 200
        assert response.json()["status"] == "ok"


def test_login_and_workspace_pages_render():
    with TestClient(app) as client:
        dashboard = client.get("/")
        reports = client.get("/reports")
        campaign = client.get("/campaigns/00000000-0000-0000-0000-000000000001")
        assert dashboard.status_code == 200
        assert "Continue with Salesforce" in dashboard.text
        assert "Less list building." in dashboard.text
        assert "More conversations." in dashboard.text
        assert 'href="/auth/salesforce/login"' in dashboard.text
        assert reports.status_code == 200
        assert "Campaign reports" in reports.text
        assert campaign.status_code == 200
        assert "Connect Salesforce to access this campaign" in campaign.text


def test_static_assets_are_served():
    with TestClient(app) as client:
        for path in ["/static/app.css", "/static/app.js", "/static/campaign.js"]:
            response = client.get(path)
            assert response.status_code == 200
            assert response.text
