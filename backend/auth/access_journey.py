"""Access journey: request -> approval -> invitation -> activation, and password recovery.

Admission is unchanged (closed whitelist, M3 invitation-only). This module only adds the *human path* to it:
  * a person can ask for access (nothing is granted by asking);
  * an operator approves/rejects; approval issues the usual single-use invitation and e-mails the activation link;
  * an active local account can reset a forgotten password through an e-mailed single-use link.
E-mail goes out through Anclora Identity's mail delivery (see app_mail.py): this service has no mail transport.
Nothing here reveals whether an address is known (callers answer generically).
"""
import os
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy.orm import Session

from backend.auth import app_mail
from backend.auth.security import (
    AUTH_PASSWORD_MIN_LENGTH, AUTH_WHITELIST_TOKEN_TTL_HOURS, generate_raw_token, hash_password,
    hash_token, record_audit_event,
)
from backend.auth.models import AuthAccessRequest, AuthPasswordReset, AuthWhitelistRow as AuthWhitelist, UserRow as User

RESET_TTL_MINUTES = 30
APP_ID = os.environ.get("ANCLORA_IDENTITY_MAIL_CLIENT_ID", "purgedoc")


def app_url() -> str:
    from backend.auth import oidc
    return oidc.ANCLORA_IDENTITY_APP_URL.rstrip("/")


def _locale(value: Optional[str]) -> str:
    return "en" if (value or "").lower().startswith("en") else "es"


def notification_recipients() -> list:
    """Who is told about new access requests: ACCESS_REQUEST_NOTIFY_EMAILS (real mailboxes), kept apart from the
    administrative permission list AUTH_ADMIN_EMAILS. Placeholder *.local addresses never receive mail."""
    raw = os.environ.get("ACCESS_REQUEST_NOTIFY_EMAILS", "")
    return [e for e in (clean_email(x) for x in raw.split(",")) if e and not e.endswith(".local")]


def clean_email(value: str) -> Optional[str]:
    email = (value or "").strip().lower()
    return email if 3 < len(email) <= 254 and "@" in email and " " not in email else None


# --- Access requests -------------------------------------------------------------------------------------------------

def submit_access_request(db: Session, email: str, display_name: Optional[str], message: Optional[str], locale: Optional[str]) -> None:
    """Record a request (one open request per address) and tell the person and the operators. Always silent on outcome."""
    address = clean_email(email)
    if not address:
        return
    lang = _locale(locale)
    user = db.query(User).filter(User.email == address).first()
    entry = db.query(AuthWhitelist).filter(AuthWhitelist.email == address).first()
    if (user and user.status == "active") or (entry and entry.status in ("active", "pending")):
        # Already admitted or already invited: asking again changes nothing and must not leak which it is.
        record_audit_event(db, "access_request_ignored", email=address, metadata={"reason": "already_known"})
        db.commit()
        return
    open_request = db.query(AuthAccessRequest).filter(AuthAccessRequest.email == address, AuthAccessRequest.status == "pending").first()
    if open_request:
        return
    request = AuthAccessRequest(
        email=address, display_name=(display_name or "").strip()[:160] or None, message=(message or "").strip()[:1000] or None,
        locale=lang, status="pending",
    )
    db.add(request)
    record_audit_event(db, "access_requested", email=address)
    db.commit()
    app_mail.send(APP_ID, "access_request_received", address, lang)
    who = f"{request.display_name} <{address}>" if request.display_name else address
    for admin in notification_recipients():
        app_mail.send(APP_ID, "access_request_owner", admin, "es", subject_name=who)


def list_access_requests(db: Session, status: Optional[str] = "pending"):
    query = db.query(AuthAccessRequest)
    if status:
        query = query.filter(AuthAccessRequest.status == status)
    return query.order_by(AuthAccessRequest.created_at.asc()).all()


def list_invitations(db: Session):
    """Admission entries (the product's own whitelist), newest first: what an operator needs to see next to requests."""
    return db.query(AuthWhitelist).order_by(AuthWhitelist.created_at.desc()).all()


def invite_directly(db: Session, email: str, locale: Optional[str], created_by: str) -> bool:
    """Operator invites someone with no prior request: usual invitation + activation e-mail. True when the mail was sent."""
    address = clean_email(email)
    if not address:
        raise ValueError("invalid_email")
    raw = issue_invitation(db, address, created_by)
    return app_mail.send(APP_ID, "access_approved", address, _locale(locale), url=activation_link(raw))


def issue_invitation(db: Session, email: str, created_by: str) -> str:
    """Create or refresh the whitelist invitation (same rules as the admin API) and return the raw token once."""
    address = clean_email(email)
    if not address:
        raise ValueError("invalid_email")
    existing = db.query(AuthWhitelist).filter(AuthWhitelist.email == address).first()
    if existing and existing.status == "active":
        raise ValueError("already_active")
    raw = generate_raw_token()
    now = datetime.now(timezone.utc)
    expires = now + timedelta(hours=AUTH_WHITELIST_TOKEN_TTL_HOURS)
    if existing:
        existing.status, existing.token_hash, existing.expires_at, existing.revoked_at, existing.updated_at = "pending", hash_token(raw), expires, None, now
    else:
        db.add(AuthWhitelist(email=address, status="pending", token_hash=hash_token(raw), expires_at=expires, created_by=created_by, created_at=now, updated_at=now))
    record_audit_event(db, "whitelist_added", email=address, metadata={"created_by": created_by, "expires_at": expires.isoformat()})
    db.commit()
    return raw


def activation_link(raw_token: str) -> str:
    return f"{app_url()}/activate?token={raw_token}"


def decide_access_request(db: Session, request_id: str, approve: bool, decided_by: str) -> AuthAccessRequest:
    request = db.query(AuthAccessRequest).filter(AuthAccessRequest.id == request_id).first()
    if not request or request.status != "pending":
        raise LookupError("not_pending")
    if approve:
        raw = issue_invitation(db, request.email, decided_by)
        request.status = "approved"
    else:
        raw = None
        request.status = "rejected"
    request.decided_by, request.decided_at = decided_by, datetime.now(timezone.utc)
    record_audit_event(db, "access_request_approved" if approve else "access_request_rejected", email=request.email, metadata={"decided_by": decided_by})
    db.commit()
    if approve:
        app_mail.send(APP_ID, "access_approved", request.email, request.locale, url=activation_link(raw))
    else:
        app_mail.send(APP_ID, "access_rejected", request.email, request.locale)
    return request


# --- Password recovery -----------------------------------------------------------------------------------------------

def request_password_reset(db: Session, email: str, locale: Optional[str]) -> None:
    """Mail a reset link when the address belongs to an active, admitted local account. Silent otherwise."""
    address = clean_email(email)
    if not address:
        return
    user = db.query(User).filter(User.email == address).first()
    entry = db.query(AuthWhitelist).filter(AuthWhitelist.email == address).first() if user else None
    if not user or user.status != "active" or not entry or entry.status != "active":
        record_audit_event(db, "password_reset_ignored", email=address)
        db.commit()
        return
    now = datetime.now(timezone.utc)
    for old in db.query(AuthPasswordReset).filter(AuthPasswordReset.user_id == user.id, AuthPasswordReset.used_at.is_(None)).all():
        old.used_at = now  # a new request retires every earlier link
    raw = generate_raw_token()
    db.add(AuthPasswordReset(user_id=user.id, token_hash=hash_token(raw), expires_at=now + timedelta(minutes=RESET_TTL_MINUTES)))
    record_audit_event(db, "password_reset_requested", email=address, user_id=user.id)
    db.commit()
    app_mail.send(APP_ID, "password_reset", address, _locale(locale), url=f"{app_url()}/reset-password?token={raw}")


def _as_utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def find_valid_reset(db: Session, token: str) -> Optional[AuthPasswordReset]:
    if not token or not token.strip():
        return None
    row = db.query(AuthPasswordReset).filter(AuthPasswordReset.token_hash == hash_token(token.strip())).first()
    if not row or row.used_at is not None or _as_utc(row.expires_at) < datetime.now(timezone.utc):
        return None
    return row


def complete_password_reset(db: Session, token: str, new_password: str) -> bool:
    if len(new_password or "") < AUTH_PASSWORD_MIN_LENGTH:
        raise ValueError("password_too_short")
    row = find_valid_reset(db, token)
    if not row:
        record_audit_event(db, "password_reset_rejected", metadata={"reason": "invalid_or_expired_token"})
        db.commit()
        return False
    user = db.query(User).filter(User.id == row.user_id).first()
    if not user or user.status != "active":
        return False
    user.password_hash = hash_password(new_password)
    row.used_at = datetime.now(timezone.utc)
    record_audit_event(db, "password_reset_completed", email=user.email, user_id=user.id)
    db.commit()
    return True
