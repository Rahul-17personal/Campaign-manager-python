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
        email_library = client.get("/campaigns")
        calling_library = client.get("/calling-campaigns")

        assert dashboard.status_code == 200
        assert "Continue with Salesforce" in dashboard.text
        assert "Less list building." in dashboard.text
        assert "More conversations." in dashboard.text
        assert 'href="/auth/salesforce/login"' in dashboard.text
        assert "Find the " in dashboard.text
        assert "right people." in dashboard.text
        assert reports.status_code == 200
        assert "Campaign reports" in reports.text
        assert campaign.status_code == 200
        assert "Connect Salesforce to access this campaign" in campaign.text
        assert email_library.status_code == 200
        assert "Connect Salesforce" in email_library.text
        assert calling_library.status_code == 200
        assert "Connect Salesforce" in calling_library.text


def test_static_assets_are_served():
    with TestClient(app) as client:
        for path in ["/static/app.css", "/static/app.js", "/static/campaign.js", "/static/campaign-library.js"]:
            response = client.get(path)
            assert response.status_code == 200
            assert response.text


def test_discovery_css_and_campaign_library_styles_are_available():
    with TestClient(app) as client:
        css = client.get("/static/app.css")
        assert css.status_code == 200
        assert ".app-topnav" in css.text
        assert ".composer-dialog" in css.text
        assert ".discover-hero" in css.text
