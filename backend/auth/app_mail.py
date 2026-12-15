"""Mail delivery through Anclora Identity (this service has no mail transport of its own).

Disabled (returns False, never raises) when ANCLORA_IDENTITY_MAIL_SECRET is not configured, so the access journey can
be switched on per environment. Only fixed template names, a recipient, a locale and a link inside this app's own
origin are sent: Identity renders the message.
"""
import logging
import os
from typing import Optional

import httpx

log = logging.getLogger("app_mail")


def _issuer() -> str:
    return os.environ.get("ANCLORA_IDENTITY_ISSUER_URL", "").rstrip("/")


def enabled() -> bool:
    return bool(os.environ.get("ANCLORA_IDENTITY_MAIL_SECRET") and _issuer())


def send(client_id: str, template: str, to: str, locale: str, url: Optional[str] = None, subject_name: Optional[str] = None) -> bool:
    if not enabled():
        log.warning("app mail disabled: %s not sent", template)
        return False
    payload = {"template": template, "to": to, "locale": locale}
    if url:
        payload["url"] = url
    if subject_name:
        payload["subjectName"] = subject_name
    try:
        response = httpx.post(
            f"{_issuer()}/internal/app-mail/{client_id}", json=payload, timeout=15.0,
            headers={"Authorization": f"Bearer {os.environ['ANCLORA_IDENTITY_MAIL_SECRET']}"},
        )
        if response.status_code != 202:
            log.error("app mail %s rejected with status %s", template, response.status_code)
            return False
        return True
    except httpx.HTTPError:
        log.error("app mail %s delivery failed", template)
        return False
