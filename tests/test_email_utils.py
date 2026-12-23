from app.email_utils import personalize_email_text, sanitize_email_html

def test_merge_fields_escape_contact_values():
    result = personalize_email_text(
        "Hi {{firstName}} from {{accountName}} — {{campaignName}}",
        {"first_name": "<script>", "last_name": "User", "email": "x@example.com", "account_name": "A&B"},
        "Q4 Outreach",
        "Sales Team",
    )
    assert "&lt;script&gt;" in result
    assert "A&amp;B" in result
    assert "Q4 Outreach" in result

def test_html_sanitizer_removes_scripts_and_unsafe_links():
    result = sanitize_email_html('<p>Hello</p><script>alert(1)</script><a href="javascript:alert(1)">click</a>')
    assert "<script" not in result
    assert "javascript:" not in result
    assert "<p>Hello</p>" in result

def test_html_sanitizer_keeps_safe_web_links():
    result = sanitize_email_html('<a href="https://example.com" target="_blank">Open</a>')
    assert 'href="https://example.com"' in result
    assert 'rel="noopener noreferrer"' in result
