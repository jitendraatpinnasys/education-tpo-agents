"""WhatsApp Cloud API. In sandbox mode nothing leaves the server; the send is only logged."""

import hashlib
import hmac
import uuid
from datetime import datetime, timedelta

import httpx

from app.config import settings


class SendFailed(Exception):
    pass


def inside_window(last_inbound_at: datetime | None, now: datetime) -> bool:
    """Meta allows free text only within 24 hours of the person's last message."""
    return bool(last_inbound_at) and now - last_inbound_at < timedelta(hours=24)


def send(phone: str, text: str, *, free_text_allowed: bool) -> dict:
    s = settings()
    if s.whatsapp_mode != "live":
        return {"status": "sandbox", "id": f"sandbox-{uuid.uuid4().hex[:10]}"}
    if free_text_allowed:
        body = {"type": "text", "text": {"body": text[:4000]}}
    else:  # outside the window: a short approved template that invites a reply
        body = {
            "type": "template",
            "template": {"name": s.whatsapp_template, "language": {"code": s.whatsapp_template_lang}},
        }
    try:
        r = httpx.post(
            f"https://graph.facebook.com/v21.0/{s.whatsapp_phone_number_id}/messages",
            headers={"Authorization": f"Bearer {s.whatsapp_token}"},
            json={"messaging_product": "whatsapp", "to": phone, **body},
            timeout=20,
        )
        r.raise_for_status()
        return {"status": "sent" if free_text_allowed else "template sent", "id": r.json()["messages"][0]["id"]}
    except (httpx.HTTPError, KeyError, IndexError, ValueError) as e:
        raise SendFailed(str(e)) from e


def signature_ok(body: bytes, header: str | None) -> bool:
    secret = settings().whatsapp_app_secret
    if not secret:
        return settings().whatsapp_mode != "live"
    expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return bool(header) and hmac.compare_digest(expected, header)
