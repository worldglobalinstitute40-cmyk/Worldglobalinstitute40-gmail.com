"""Email (SMTP) and WhatsApp (Meta WhatsApp Cloud API) notifications.

Nothing is ever reported as "sent" unless the provider accepted it.
When a channel is not configured, the message is recorded in
``notification_log`` with status ``not_configured`` so admins can see
exactly what would have been sent.
"""
from __future__ import annotations

import json
import logging
import re
import smtplib
import ssl
import urllib.error
import urllib.request
from email.message import EmailMessage

from flask import current_app, render_template

from ..db import get_db
from ..util import get_setting, now_iso, to_e164_pk

log = logging.getLogger("wgi.notify")


def _log(channel, recipient, subject, body, status, error=None):
    # never store one-time codes in the log
    body = re.sub(r"Code: \d{6}", "Code: ••••••", body or "")
    get_db().insert("notification_log", {
        "channel": channel, "recipient": recipient, "subject": subject,
        "body": (body or "")[:4000], "status": status, "error": (error or "")[:1000],
        "created_at": now_iso(),
    })


def email_configured() -> bool:
    c = current_app.config
    return bool(c.get("SMTP_HOST") and c.get("MAIL_FROM"))


def send_email(to: str, subject: str, heading: str, lines: list[str], cta: tuple[str, str] | None = None,
               code: str | None = None) -> str:
    """Send a branded HTML email. Returns status: sent / failed / not_configured."""
    c = current_app.config
    if c.get("TESTING"):
        current_app.extensions.setdefault("outbox", []).append({"to": to, "subject": subject, "code": code})
    if get_setting(get_db(), "email_enabled", "1") != "1":
        _log("email", to, subject, " | ".join(lines), "not_configured", "Email notifications disabled by admin")
        return "not_configured"
    html = render_template("email/message.html", heading=heading, lines=lines, cta=cta, code=code)
    text = "\n\n".join([heading, *lines, *( [f"Code: {code}"] if code else []), *( [f"{cta[0]}: {cta[1]}"] if cta else [])])
    if not email_configured():
        _log("email", to, subject, text, "not_configured", "SMTP_HOST / MAIL_FROM not set")
        if c.get("DEBUG") or c.get("TESTING"):
            log.warning("[DEV EMAIL NOT SENT] to=%s subject=%s\n%s", to, subject, text)
        return "not_configured"
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = c["MAIL_FROM"]
    msg["To"] = to
    msg.set_content(text)
    msg.add_alternative(html, subtype="html")
    try:
        port = int(c.get("SMTP_PORT") or 587)
        if port == 465:
            server = smtplib.SMTP_SSL(c["SMTP_HOST"], port, context=ssl.create_default_context(), timeout=20)
        else:
            server = smtplib.SMTP(c["SMTP_HOST"], port, timeout=20)
            server.starttls(context=ssl.create_default_context())
        if c.get("SMTP_USER"):
            server.login(c["SMTP_USER"], c["SMTP_PASSWORD"])
        server.send_message(msg)
        server.quit()
        _log("email", to, subject, text, "sent")
        return "sent"
    except Exception as e:  # noqa: BLE001
        log.exception("Email send failed")
        _log("email", to, subject, text, "failed", str(e))
        return "failed"


def whatsapp_configured() -> bool:
    c = current_app.config
    return bool(c.get("WHATSAPP_TOKEN") and c.get("WHATSAPP_PHONE_NUMBER_ID"))


def send_whatsapp(to_number: str, text: str) -> str:
    """Send via Meta WhatsApp Cloud API using an approved template with one body parameter.

    Business-initiated messages require a pre-approved template; configure its
    name in WHATSAPP_TEMPLATE (with one {{1}} body variable) and language in
    WHATSAPP_TEMPLATE_LANG.
    """
    c = current_app.config
    recipient = to_e164_pk(to_number)
    if get_setting(get_db(), "whatsapp_enabled", "1") != "1":
        _log("whatsapp", recipient, None, text, "not_configured", "WhatsApp notifications disabled by admin")
        return "not_configured"
    if not whatsapp_configured():
        _log("whatsapp", recipient, None, text, "not_configured", "WHATSAPP_TOKEN / WHATSAPP_PHONE_NUMBER_ID not set")
        return "not_configured"
    url = f"https://graph.facebook.com/{c.get('WHATSAPP_API_VERSION', 'v21.0')}/{c['WHATSAPP_PHONE_NUMBER_ID']}/messages"
    payload = {
        "messaging_product": "whatsapp",
        "to": recipient,
        "type": "template",
        "template": {
            "name": c.get("WHATSAPP_TEMPLATE", "admin_alert"),
            "language": {"code": c.get("WHATSAPP_TEMPLATE_LANG", "en")},
            "components": [{"type": "body", "parameters": [{"type": "text", "text": text[:1000]}]}],
        },
    }
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), method="POST", headers={
        "Authorization": f"Bearer {c['WHATSAPP_TOKEN']}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            body = r.read().decode()
        _log("whatsapp", recipient, None, text, "sent", body[:500])
        return "sent"
    except urllib.error.HTTPError as e:
        _log("whatsapp", recipient, None, text, "failed", f"{e.code}: {e.read().decode()[:800]}")
    except Exception as e:  # noqa: BLE001
        _log("whatsapp", recipient, None, text, "failed", str(e))
    return "failed"


def admin_alert(subject: str, lines: list[str], link: str | None = None):
    """Notify the academy's admin email and WhatsApp number."""
    db = get_db()
    email = get_setting(db, "admin_notify_email", current_app.config["SUPERADMIN_EMAIL"])
    wa = get_setting(db, "admin_notify_whatsapp", current_app.config["ADMIN_WHATSAPP"])
    send_email(email, f"[WGI Admin] {subject}", subject, lines, cta=("Open admin panel", link) if link else None)
    send_whatsapp(wa, f"{subject}: " + " · ".join(lines)[:900])
