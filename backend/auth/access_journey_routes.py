from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

import hmac
import os
import time
from typing import Dict, List

from backend.auth import access_journey as journey
from backend.auth.database import get_db
from backend.auth.dependencies import get_current_admin_user
from backend.auth.models import UserRow as User
from backend.auth.security import AUTH_PASSWORD_MIN_LENGTH, hash_token

router = APIRouter(prefix="/auth", tags=["auth", "access-journey"])


class _Limits:
    """Sliding-window limiter, per process (enough for the single API container; Identity also rate-limits mail)."""

    def __init__(self):
        self._hits: Dict[str, List[float]] = {}

    def is_rate_limited(self, key: str, limit: int, window: float) -> bool:
        now = time.time()
        hits = [t for t in self._hits.get(key, []) if now - t < window]
        if len(hits) >= limit:
            self._hits[key] = hits
            return True
        hits.append(now)
        self._hits[key] = hits
        return False


_limits = _Limits()
GENERIC = {"status": "received"}


def _throttled(request: Request, scope: str, email: str, per_ip: int = 8, per_email: int = 3) -> bool:
    forwarded = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
    ip = forwarded or (request.client.host if request.client else "unknown")
    return (
        _limits.is_rate_limited(f"{scope}:ip:{ip}", per_ip, 900)
        or _limits.is_rate_limited(f"{scope}:email:{hash_token((email or '').strip().lower())}", per_email, 3600)
    )


class AccessRequestIn(BaseModel):
    email: str
    display_name: Optional[str] = None
    message: Optional[str] = None
    locale: Optional[str] = None


class RecoveryIn(BaseModel):
    email: str
    locale: Optional[str] = None


class ResetIn(BaseModel):
    token: str
    password: str


@router.post("/access-requests", status_code=202)
def create_access_request(body: AccessRequestIn, request: Request, db: Session = Depends(get_db)):
    """Public. Asking grants nothing; the answer is identical whatever the address is."""
    if not _throttled(request, "access-request", body.email):
        journey.submit_access_request(db, body.email, body.display_name, body.message, body.locale)
    return GENERIC


@router.post("/password-recovery", status_code=202)
def password_recovery(body: RecoveryIn, request: Request, db: Session = Depends(get_db)):
    """Public. Mails a reset link only to an active, admitted local account; the answer never says which."""
    if not _throttled(request, "password-recovery", body.email):
        journey.request_password_reset(db, body.email, body.locale)
    return GENERIC


@router.get("/password-reset/validate")
def validate_reset(token: str, db: Session = Depends(get_db)):
    if not journey.find_valid_reset(db, token):
        raise HTTPException(status_code=400, detail="Enlace no válido, caducado o ya utilizado.")
    return {"valid": True}


@router.post("/password-reset")
def reset_password(body: ResetIn, request: Request, db: Session = Depends(get_db)):
    if _throttled(request, "password-reset", body.token[:16], per_ip=15, per_email=10):
        raise HTTPException(status_code=429, detail="Demasiados intentos. Inténtalo más tarde.")
    try:
        done = journey.complete_password_reset(db, body.token, body.password)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"La contraseña debe tener al menos {AUTH_PASSWORD_MIN_LENGTH} caracteres.")
    if not done:
        raise HTTPException(status_code=400, detail="Enlace no válido, caducado o ya utilizado.")
    return {"status": "password_updated"}


# --- Operator (admin) -----------------------------------------------------------------------------------------------

@router.get("/access-requests")
def list_requests(status: Optional[str] = "pending", admin: User = Depends(get_current_admin_user), db: Session = Depends(get_db)):
    return [
        {"id": r.id, "email": r.email, "display_name": r.display_name, "message": r.message, "status": r.status, "created_at": r.created_at}
        for r in journey.list_access_requests(db, status)
    ]


@router.post("/access-requests/{request_id}/approve")
def approve_request(request_id: str, admin: User = Depends(get_current_admin_user), db: Session = Depends(get_db)):
    try:
        decided = journey.decide_access_request(db, request_id, True, admin.email)
    except (LookupError, ValueError):
        raise HTTPException(status_code=404, detail="Solicitud no encontrada o ya resuelta.")
    return {"id": decided.id, "status": decided.status}


@router.post("/access-requests/{request_id}/reject")
def reject_request(request_id: str, admin: User = Depends(get_current_admin_user), db: Session = Depends(get_db)):
    try:
        decided = journey.decide_access_request(db, request_id, False, admin.email)
    except LookupError:
        raise HTTPException(status_code=404, detail="Solicitud no encontrada o ya resuelta.")
    return {"id": decided.id, "status": decided.status}


# --- Operator API (Anclora Command Center) -----------------------------------------------------------------------------
# Same admission mechanics as the admin endpoints and the CLI (they all call access_journey); this only adds a service
# credential so a central console can drive them. Disabled unless OPERATOR_ACCESS_TOKEN_SHA256 is configured.

def require_operator(request: Request, authorization: Optional[str] = Header(default=None)) -> str:
    expected = os.environ.get("OPERATOR_ACCESS_TOKEN_SHA256", "").strip().lower()
    if not expected:
        raise HTTPException(status_code=404, detail="Not found")
    forwarded = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
    ip = forwarded or (request.client.host if request.client else "unknown")
    presented = authorization[7:].strip() if authorization and authorization.lower().startswith("bearer ") else ""
    if not presented or not hmac.compare_digest(hash_token(presented), expected):
        if _limits.is_rate_limited(f"operator-fail:{ip}", 10, 900):
            raise HTTPException(status_code=429, detail="Demasiados intentos.")
        raise HTTPException(status_code=401, detail="Credencial de operador no válida.")
    return "command_center"


class OperatorInviteIn(BaseModel):
    email: str
    locale: Optional[str] = None
    suppress_mail: bool = False


@router.get("/operator/access-requests")
def operator_list_requests(status: Optional[str] = None, operator: str = Depends(require_operator), db: Session = Depends(get_db)):
    """status: pending | approved | rejected; omitted = full history. Newest first."""
    rows = journey.list_access_requests(db, status if status in ("pending", "approved", "rejected") else None)
    rows = sorted(rows, key=lambda r: r.created_at, reverse=True)
    return [
        {"id": r.id, "email": r.email, "display_name": r.display_name, "message": r.message, "locale": r.locale, "status": r.status,
         "created_at": r.created_at, "decided_by": r.decided_by, "decided_at": r.decided_at}
        for r in rows
    ]


@router.get("/operator/invitations")
def operator_list_invitations(operator: str = Depends(require_operator), db: Session = Depends(get_db)):
    return [
        {"email": w.email, "status": w.status, "expires_at": w.expires_at, "created_by": w.created_by, "created_at": w.created_at, "activated_at": w.activated_at}
        for w in journey.list_invitations(db)
    ]


@router.post("/operator/access-requests/{request_id}/approve")
def operator_approve(request_id: str, operator: str = Depends(require_operator), db: Session = Depends(get_db)):
    try:
        decided = journey.decide_access_request(db, request_id, True, operator)
    except (LookupError, ValueError):
        raise HTTPException(status_code=404, detail="Solicitud no encontrada o ya resuelta.")
    return {"id": decided.id, "status": decided.status, "mail_configured": journey.app_mail.enabled()}


@router.post("/operator/access-requests/{request_id}/reject")
def operator_reject(request_id: str, operator: str = Depends(require_operator), db: Session = Depends(get_db)):
    try:
        decided = journey.decide_access_request(db, request_id, False, operator)
    except LookupError:
        raise HTTPException(status_code=404, detail="Solicitud no encontrada o ya resuelta.")
    return {"id": decided.id, "status": decided.status, "mail_configured": journey.app_mail.enabled()}


@router.post("/operator/invitations")
def operator_invite(body: OperatorInviteIn, operator: str = Depends(require_operator), db: Session = Depends(get_db)):
    if body.suppress_mail:
        address = journey.clean_email(body.email)
        if not address:
            raise HTTPException(status_code=400, detail="Correo no válido.")
        try:
            raw = journey.issue_invitation(db, address, operator)
        except ValueError as err:
            if str(err) == "already_active":
                return {"status": "already_active", "mail_sent": False, "app_url": journey.app_url()}
            raise HTTPException(status_code=400, detail="Correo no válido.")
        return {"status": "invited", "mail_sent": False, "activation_url": journey.activation_link(raw)}
    try:
        sent = journey.invite_directly(db, body.email, body.locale, operator)
    except ValueError as err:
        raise HTTPException(status_code=400, detail="Correo no válido." if str(err) == "invalid_email" else "Esa dirección ya tiene acceso activo.")
    return {"status": "invited", "mail_sent": sent}
