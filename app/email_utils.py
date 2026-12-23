import re
from html import escape
import bleach

ALLOWED_TAGS = {
    "p", "br", "strong", "b", "em", "i", "u", "ul", "ol", "li",
    "h1", "h2", "h3", "blockquote", "div", "span", "a", "img",
}
ALLOWED_ATTRIBUTES = {
    "a": ["href", "target", "rel"],
    "img": ["src", "alt"],
}
ALLOWED_PROTOCOLS = {"http", "https", "mailto", "cid"}

def sanitize_email_html(source: str) -> str:
    return bleach.clean(
        source or "",
        tags=ALLOWED_TAGS,
        attributes=ALLOWED_ATTRIBUTES,
        protocols=ALLOWED_PROTOCOLS,
        strip=True,
        strip_comments=True,
    ).strip()

def personalize_email_text(template: str, contact: dict, campaign_name: str, sender_name: str = "Your account team") -> str:
    values = {
        "senderName": sender_name,
        "firstName": contact.get("first_name") or "there",
        "lastName": contact.get("last_name") or "",
        "fullName": " ".join(part for part in [contact.get("first_name"), contact.get("last_name")] if part) or "there",
        "email": contact.get("email") or "",
        "accountName": contact.get("account_name") or "your organization",
        "industry": contact.get("account_industry") or "your industry",
        "campaignName": campaign_name,
    }
    pattern = re.compile(r"\{\{\s*(firstName|lastName|fullName|email|accountName|industry|campaignName|senderName)\s*\}\}", re.I)
    def replace(match):
        key = next((item for item in values if item.lower() == match.group(1).lower()), "firstName")
        return escape(str(values[key]), quote=True)
    return pattern.sub(replace, template)
