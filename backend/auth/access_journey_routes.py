from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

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
