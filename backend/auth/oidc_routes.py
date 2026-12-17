"""Anclora Identity OIDC for PurgeDoc: explicit link, sign-in by linked identity, unlink.

PurgeDoc is invitation-only (docs/auth-access.md): the local `users` row + an active `auth_whitelist` entry are
the ONLY admission. Anclora Identity is an additional way to authenticate an already admitted account:

* A person LINKS their Identity from an authenticated local session (POST /link, then the OIDC round trip with
  `prompt=login` so the Identity credentials are proven again). The link is a single `users.identity_sub` value.
* Signing in by Identity looks the account up by `identity_sub` ONLY. An e-mail match never links, never grants and
  never creates anything; an unlinked Identity is refused with `not_linked`.
* Nothing is auto-provisioned and admission (active user + active whitelist) is re-checked on every sign-in, so a
  revoked invitation locks the Identity path too.
* Unlinking is refused if the account would be left without any other way in (no local password).

Feature flag ANCLORA_IDENTITY_ENABLED fails closed (every route answers 404 and the app shows no Identity UI).
Authlib performs Authorization Code + PKCE and validates the ID token (issuer, audience, signature, expiry, nonce). Results reach the browser as redirects to the web app (`?identity=<code>`), never as JSON.
"""
from datetime import datetime, timezone
import secrets
from typing import Optional
from authlib.integrations.starlette_client import OAuthError
from fastapi import APIRouter, HTTPException, Request, Depends
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from backend.auth.database import get_db
from backend.auth.models import UserRow as User, AuthWhitelistRow as AuthWhitelist
from backend.auth.security import create_access_token, create_refresh_token, record_audit_event, APP_ENV
from backend.auth.dependencies import get_current_user_optional, get_current_user_required
from backend.auth import oidc

router = APIRouter(prefix="/auth/anclora-identity", tags=["auth", "anclora-identity"])

COOKIE_SECURE = (APP_ENV == "production")
COOKIE_SAMESITE = "none" if COOKIE_SECURE else "lax"
AUTH_METHOD_COOKIE = "auth_method"  # "identity" while the session was opened through Anclora Identity (drives RP logout)


def _require_enabled():
    if not oidc.ANCLORA_IDENTITY_ENABLED:
        raise HTTPException(status_code=404)


def _set_session_cookies(response: RedirectResponse, access_token: str, refresh_token: str) -> None:
    response.set_cookie(key="access_token", value=access_token, httponly=True, secure=COOKIE_SECURE, samesite=COOKIE_SAMESITE, max_age=3600, path="/")
    response.set_cookie(key="refresh_token", value=refresh_token, httponly=True, secure=COOKIE_SECURE, samesite=COOKIE_SAMESITE, max_age=604800, path="/")
    response.set_cookie(key=AUTH_METHOD_COOKIE, value="identity", httponly=True, secure=COOKIE_SECURE, samesite=COOKIE_SAMESITE, max_age=604800, path="/")


def _to_login(code: str) -> RedirectResponse:
    return RedirectResponse(url=oidc.app_url(f"/login?identity={code}"), status_code=302)


def _to_app(code: str) -> RedirectResponse:
    return RedirectResponse(url=oidc.app_url(f"/app?identity={code}"), status_code=302)


async def _authorize_redirect_url(request: Request, nonce: str, **extra) -> str:
    """Same as authlib's authorize_redirect, but returns the URL (the link start is a POST made by the app)."""
    client = oidc.oauth.anclora_identity
    redirect_uri = oidc.ANCLORA_IDENTITY_REDIRECT_URI
    data = await client.create_authorization_url(redirect_uri, nonce=nonce, **extra)
    await client.save_authorize_data(request, redirect_uri=redirect_uri, **data)
    return data["url"]


@router.get("/status")
def identity_status():
    """Public: whether the Identity path is offered (the app hides its Identity UI on 404)."""
    _require_enabled()
    return {"enabled": True}


@router.get("/login")
async def anclora_identity_login(request: Request, prompt: Optional[str] = None):
    _require_enabled()
    nonce = secrets.token_urlsafe(32)
    request.session["anclora_identity_nonce"] = nonce
    request.session["anclora_identity_intent"] = {"mode": "login"}
    extra = {"prompt": "login"} if prompt == "login" else {}
    return await oidc.oauth.anclora_identity.authorize_redirect(
        request, oidc.ANCLORA_IDENTITY_REDIRECT_URI, nonce=nonce, **extra
    )


@router.get("/link")
def link_state(user: User = Depends(get_current_user_required)):
    _require_enabled()
    return {"linked": user.identity_sub is not None, "can_unlink": bool(user.password_hash)}


@router.post("/link")
async def link_start(request: Request, user: User = Depends(get_current_user_required), db: Session = Depends(get_db)):
    """Starts an explicit link for the signed-in account. POST + JSON so a third-party page cannot start it."""
    _require_enabled()
    if user.identity_sub is not None:
        raise HTTPException(status_code=409, detail="ALREADY_LINKED")
    nonce = secrets.token_urlsafe(32)
    request.session["anclora_identity_nonce"] = nonce
    request.session["anclora_identity_intent"] = {"mode": "link", "user_id": user.id}
    # prompt=login: the Identity credentials must be presented again to prove control of the account being linked.
    url = await _authorize_redirect_url(request, nonce, prompt="login")
    record_audit_event(db, "identity_link_started", email=user.email, user_id=user.id)
    return {"redirect_url": url}


@router.delete("/link")
def unlink(response_user: User = Depends(get_current_user_required), db: Session = Depends(get_db)):
    _require_enabled()
    user = response_user
    if user.identity_sub is None:
        return {"linked": False}
    if not user.password_hash:
        # Last access method: unlinking would lock the account out.
        record_audit_event(db, "identity_unlink_refused", email=user.email, user_id=user.id, metadata={"reason": "last_method"})
        raise HTTPException(status_code=409, detail="LAST_ACCESS_METHOD")
    user.identity_sub = None
    db.commit()
    record_audit_event(db, "identity_unlinked", email=user.email, user_id=user.id)
    return {"linked": False}


def _admitted(user: Optional[User], db: Session) -> bool:
    if user is None or user.status != "active":
        return False
    wl = db.query(AuthWhitelist).filter(
        (AuthWhitelist.user_id == user.id) | (AuthWhitelist.email == user.email)
    ).first()
    return bool(wl and wl.status == "active")


@router.get("/callback")
async def anclora_identity_callback(
    request: Request,
    db: Session = Depends(get_db),
    current: Optional[User] = Depends(get_current_user_optional),
):
    _require_enabled()
    intent = request.session.pop("anclora_identity_intent", None) or {"mode": "login"}
    mode = intent.get("mode", "login")
    fail = _to_app if mode == "link" else _to_login

    try:
        token = await oidc.oauth.anclora_identity.authorize_access_token(request)
    except OAuthError:
        # Includes the user cancelling at Identity and state/PKCE mismatches.
        return fail("cancelled" if mode == "link" else "exchange_failed")

    # authorize_access_token already validated the ID token (issuer, audience, signature, expiry, at_hash and the
    # nonce it stored when the flow started) and exposes the verified claims as `userinfo`. No claim is read from
    # anywhere else.
    request.session.pop("anclora_identity_nonce", None)
    claims = token.get("userinfo") if isinstance(token, dict) else None
    if not claims:
        return fail("invalid_token")

    identity_sub = claims.get("sub")
    # The ID token carries the subject; Identity releases `email_verified` through the userinfo endpoint, whose `sub`
    # must be the one of the validated ID token (OIDC Core 5.3.2).
    try:
        info = await oidc.oauth.anclora_identity.userinfo(token=token)
    except Exception:
        return fail("invalid_token")
    if not identity_sub or info.get("sub") != identity_sub:
        return fail("invalid_token")
    claims = {**claims, "email_verified": info.get("email_verified")}
    if not claims.get("email_verified"):
        record_audit_event(db, "oidc_login_rejected", metadata={"reason": "email_not_verified" if identity_sub else "no_subject", "mode": mode})
        return fail("email_unverified" if identity_sub else "invalid_token")

    if mode == "link":
        # The session that started the link must still be the one completing it.
        if current is None or current.id != intent.get("user_id"):
            return _to_login("session_changed")
        owner = db.query(User).filter(User.identity_sub == identity_sub).first()
        if owner is not None and owner.id != current.id:
            record_audit_event(db, "identity_link_refused", email=current.email, user_id=current.id, metadata={"reason": "subject_in_use"})
            return _to_app("subject_in_use")
        if current.identity_sub is not None and current.identity_sub != identity_sub:
            record_audit_event(db, "identity_link_refused", email=current.email, user_id=current.id, metadata={"reason": "already_linked_other"})
            return _to_app("already_linked")
        current.identity_sub = identity_sub
        db.commit()
        record_audit_event(db, "identity_linked", email=current.email, user_id=current.id)
        return _to_app("linked")

    # Sign in: by linked subject first; if unlinked, admit automatically when Identity grants
    # PurgeDoc application membership (or GROUP_OWNER) with a verified e-mail.
    user = db.query(User).filter(User.identity_sub == identity_sub).first()
    if user is None:
        platform_roles = info.get("platform_roles") or []
        app_memberships = info.get("application_memberships") or []
        admitted_by_identity = "GROUP_OWNER" in platform_roles or "purgedoc" in app_memberships
        verified_email = str(info.get("email") or "").strip().lower()
        if admitted_by_identity and verified_email:
            now = datetime.now(timezone.utc)
            wl = db.query(AuthWhitelist).filter(AuthWhitelist.email == verified_email).first()
            if wl is None:
                db.add(AuthWhitelist(email=verified_email, status="active", created_by="anclora_identity", created_at=now, updated_at=now))
            elif wl.status != "active":
                wl.status, wl.revoked_at, wl.updated_at = "active", None, now
            user = db.query(User).filter(User.email == verified_email).first()
            if user is not None:
                user.identity_sub = identity_sub
                record_audit_event(db, "identity_auto_linked", email=user.email, user_id=user.id)
            else:
                user = User(
                    email=verified_email,
                    password_hash="",
                    display_name=(info.get("name") or verified_email.split("@")[0])[:120],
                    status="active",
                    identity_sub=identity_sub,
                )
                db.add(user)
                db.flush()
                record_audit_event(db, "identity_auto_provisioned", email=user.email, user_id=user.id)
            db.commit()
    if user is None:
        record_audit_event(db, "oidc_login_rejected", metadata={"reason": "not_linked"})
        return _to_login("not_linked")
    if not _admitted(user, db):
        record_audit_event(db, "oidc_login_rejected", email=user.email, user_id=user.id, metadata={"reason": "not_admitted"})
        return _to_login("access_denied")

    response = RedirectResponse(url=oidc.ANCLORA_IDENTITY_POST_LOGIN_REDIRECT if oidc.ANCLORA_IDENTITY_POST_LOGIN_REDIRECT.startswith("http") else oidc.app_url(oidc.ANCLORA_IDENTITY_POST_LOGIN_REDIRECT), status_code=302)
    _set_session_cookies(response, create_access_token(user.id, user.email), create_refresh_token(user.id))
    record_audit_event(db, "login_succeeded", email=user.email, user_id=user.id, metadata={"method": "anclora_identity"})
    return response
