import re
from html import escape

ALLOWED_TAGS = {
    "p", "br", "strong", "b", "em", "i", "u", "ul", "ol", "li",
    "h1", "h2", "h3", "blockquote", "div", "span", "a", "img",
}

def sanitize_email_html(source: str) -> str:
    html = re.sub(r"<!--[\\s\\S]*?-->", "", source or "")
    html = re.sub(r"<(script|style|iframe|object|embed|form|video|audio)[^>]*>[\\s\\S]*?</\\1\\s*>", "", html, flags=re.I)
    html = re.sub(r"<(script|style|iframe|object|embed|form|video|audio)[^>]*/?\\s*>", "", html, flags=re.I)
    tag_re = re.compile(r"<\\/?([a-z0-9-]+)\\b([^>]*)>", re.I)

    def clean_tag(match):
        full, raw_tag, attributes = match.group(0), match.group(1).lower(), match.group(2)
        if raw_tag not in ALLOWED_TAGS:
            return ""
        if full.startswith("</"):
            return "" if raw_tag == "br" else "</" + raw_tag + ">"
        if raw_tag == "br":
            return "<br>"
        if raw_tag == "img":
            src = re.search(r"""\\bsrc\\s*=\\s*(?:"([^"]*)"|'([^']*)'|([^\\s>]+))""", attributes, re.I)
            value = next((part for part in (src.group(1), src.group(2), src.group(3)) if part is not None), "") if src else ""
            if not re.fullmatch(r"cid:[A-Za-z0-9._-]+", value, re.I):
                return ""
            alt = re.search(r"""\\balt\\s*=\\s*(?:"([^"]*)"|'([^']*)')""", attributes, re.I)
            alt_value = (alt.group(1) or alt.group(2) or "") if alt else ""
            return '<img src="' + escape(value, quote=True) + '" alt="' + escape(alt_value, quote=True) + '" />'
        if raw_tag != "a":
            return "<" + raw_tag + ">"
        href = re.search(r"""\\bhref\\s*=\\s*(?:"([^"]*)"|'([^']*)'|([^\\s>]+))""", attributes, re.I)
        value = next((part for part in (href.group(1), href.group(2), href.group(3)) if part is not None), "") if href else ""
        if not re.match(r"^(https?:|mailto:)", value.strip(), re.I):
            return "<a>"
        target = re.search(r"""\\btarget\\s*=\\s*(?:"([^"]*)"|'([^']*)'|([^\\s>]+))""", attributes, re.I)
        target_value = next((part for part in (target.group(1), target.group(2), target.group(3)) if part is not None), "") if target else ""
        safe_target = ' target="_blank" rel="noopener noreferrer"' if target_value == "_blank" else ""
        return '<a href="' + escape(value, quote=True) + '"' + safe_target + ">"

    return tag_re.sub(clean_tag, html).strip()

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
    pattern = re.compile(r"\\{\\{\\s*(firstName|lastName|fullName|email|accountName|industry|campaignName|senderName)\\s*\\}\\}", re.I)
    def replace(match):
        key = next((item for item in values if item.lower() == match.group(1).lower()), "firstName")
        return escape(str(values[key]), quote=True)
    return pattern.sub(replace, template)
