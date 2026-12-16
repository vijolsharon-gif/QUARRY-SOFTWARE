"""Provider-pluggable WhatsApp & SMS notification service."""
import httpx

from .. import audit
from ..config import settings
from ..models import NotificationLog, uid


def send_notification(ctx, *, channel: str, recipient: str, entity_type: str, entity_id: str, message: str) -> NotificationLog:
    provider = settings.notify_provider
    status = "sent"
    provider_ref = None
    error = None

    if provider == "webhook":
        if not settings.notify_webhook_url:
            status, error = "failed", "QMS_NOTIFY_WEBHOOK_URL is not configured"
        else:
            try:
                hdr = {"Authorization": f"Bearer {settings.notify_api_key}"} if settings.notify_api_key else {}
                r = httpx.post(
                    settings.notify_webhook_url,
                    json={"channel": channel, "recipient": recipient, "message": message,
                          "entity_type": entity_type, "entity_id": entity_id},
                    headers=hdr,
                    timeout=10,
                )
                r.raise_for_status()
                provider_ref = r.json().get("id") if r.headers.get("content-type", "").startswith("application/json") else "webhook-ok"
            except Exception as e:
                status, error = "failed", str(e)
    else:
        provider_ref = f"SIM-{uid()[:8]}"

    log = audit.create(
        ctx,
        NotificationLog,
        action="notification_send",
        channel=channel,
        recipient=recipient,
        entity_type=entity_type,
        entity_id=entity_id,
        message=message,
        provider=provider,
        status=status,
        provider_ref=provider_ref,
        error=error,
    )
    return log
