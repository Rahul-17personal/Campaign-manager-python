import asyncio

from app.ai import generate_campaign_email_draft


def test_email_draft_falls_back_to_editable_merge_field_template(monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "anthropic_api_key", "")
    result = asyncio.run(generate_campaign_email_draft("", "Test campaign", ["Technology"]))

    assert result["source"] == "industry-template"
    assert "{{firstName}}" in result["html"]
    assert "{{accountName}}" in result["html"]
    assert result["subject"]
