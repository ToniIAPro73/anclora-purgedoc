"""Access journey: request -> approval -> invitation -> activation, and password recovery. No real mail, no real DB."""
import re
import uuid

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.auth import access_journey as journey
from backend.auth import app_mail
from backend.auth.access_journey_routes import _limits, router as journey_router
from backend.auth.database import SessionLocal, engine
from backend.auth.models import AuthAccessRequest, AuthBase, AuthPasswordReset, AuthWhitelistRow as AuthWhitelist, UserRow as User
from backend.auth.routes import router as auth_router
from backend.auth.security import hash_password, hash_token

AuthBase.metadata.create_all(bind=engine)  # throw-away test database; never the production one
PW = "CorrectHorseBattery1!"
NEW_PW = "AnotherLongPassword2@"


@pytest.fixture(autouse=True)
def outbox(monkeypatch):
    sent = []
    monkeypatch.setattr(app_mail, "send", lambda client_id, template, to, locale, url=None, subject_name=None: sent.append({"template": template, "to": to, "locale": locale, "url": url}) or True)
    monkeypatch.setattr(journey, "app_url", lambda: "https://app.example")
    monkeypatch.setenv("AUTH_ADMIN_EMAILS", "admin@anclora.local")
    monkeypatch.setenv("ACCESS_REQUEST_NOTIFY_EMAILS", "owner@example.com, qa@anclora.local")
    _limits._hits.clear()
    return sent


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(auth_router, prefix="/api")
    app.include_router(journey_router, prefix="/api")
    return TestClient(app)


def _email():
    return f"person.{uuid.uuid4().hex[:8]}@example.com"


def _active_user(email):
    db = SessionLocal()
    user = User(email=email, password_hash=hash_password(PW), display_name="P", status="active")
    db.add(user); db.flush()
    db.add(AuthWhitelist(email=email, status="active", user_id=user.id, created_by="test"))
    db.commit(); db.close()


def test_access_request_notifies_requester_and_owner_and_grants_nothing(client, outbox):
    email = _email()
    r = client.post("/api/auth/access-requests", json={"email": email, "display_name": "Ana", "locale": "en"})
    assert r.status_code == 202 and r.json() == {"status": "received"}
    assert [m["template"] for m in outbox] == ["access_request_received", "access_request_owner"]
    assert outbox[0]["to"] == email and outbox[0]["locale"] == "en" and outbox[1]["to"] == "owner@example.com"
    db = SessionLocal()
    assert db.query(AuthWhitelist).filter(AuthWhitelist.email == email).first() is None  # nothing granted by asking
    assert db.query(User).filter(User.email == email).first() is None
    db.close()
    # login stays impossible
    assert client.post("/api/auth/login", json={"email": email, "password": PW}).status_code == 401


def test_request_answer_is_identical_for_known_and_unknown_addresses_and_does_not_duplicate(client, outbox):
    known = _email(); _active_user(known)
    a = client.post("/api/auth/access-requests", json={"email": known})
    b = client.post("/api/auth/access-requests", json={"email": _email()})
    assert (a.status_code, a.json()) == (b.status_code, b.json())
    fresh = _email()
    client.post("/api/auth/access-requests", json={"email": fresh}); client.post("/api/auth/access-requests", json={"email": fresh})
    db = SessionLocal()
    assert len(journey.list_access_requests(db, "pending")) >= 1
    assert db.query(AuthAccessRequest).filter(AuthAccessRequest.email == fresh).count() == 1
    db.close()


def test_approval_issues_the_usual_invitation_and_activation_admits(client, outbox):
    email = _email()
    client.post("/api/auth/access-requests", json={"email": email, "locale": "es"})
    db = SessionLocal()
    request = [r for r in journey.list_access_requests(db) if r.email == email][0]
    journey.decide_access_request(db, request.id, True, "operator")
    db.close()
    approved = [m for m in outbox if m["template"] == "access_approved"][-1]
    assert approved["to"] == email and approved["url"].startswith("https://app.example/activate?token=")
    token = re.search(r"token=(.+)$", approved["url"]).group(1)
    assert client.get("/api/auth/activation/validate", params={"token": token}).json()["email"] == email
    r = client.post("/api/auth/activate", json={"token": token, "password": PW, "display_name": "Ana"})
    assert r.status_code == 200
    assert client.post("/api/auth/login", json={"email": email, "password": PW}).status_code == 200
    # the link is single-use
    assert client.post("/api/auth/activate", json={"token": token, "password": PW}).status_code == 400


def test_rejection_mails_the_person_and_creates_no_invitation(client, outbox):
    email = _email()
    client.post("/api/auth/access-requests", json={"email": email})
    db = SessionLocal()
    request = [r for r in journey.list_access_requests(db) if r.email == email][0]
    journey.decide_access_request(db, request.id, False, "operator")
    assert db.query(AuthWhitelist).filter(AuthWhitelist.email == email).first() is None
    db.close()
    assert outbox[-1]["template"] == "access_rejected"
    with pytest.raises(LookupError):
        db = SessionLocal(); journey.decide_access_request(db, request.id, True, "operator")


def test_password_recovery_resets_through_a_single_use_expiring_link(client, outbox):
    email = _email(); _active_user(email)
    assert client.post("/api/auth/password-recovery", json={"email": email, "locale": "es"}).status_code == 202
    mail = outbox[-1]
    assert mail["template"] == "password_reset" and mail["url"].startswith("https://app.example/reset-password?token=")
    token = mail["url"].split("token=")[1]
    assert client.get("/api/auth/password-reset/validate", params={"token": token}).status_code == 200
    assert client.post("/api/auth/password-reset", json={"token": token, "password": "short"}).status_code == 400
    assert client.post("/api/auth/password-reset", json={"token": token, "password": NEW_PW}).status_code == 200
    assert client.post("/api/auth/login", json={"email": email, "password": PW}).status_code == 401  # old password is gone
    assert client.post("/api/auth/login", json={"email": email, "password": NEW_PW}).status_code == 200
    assert client.post("/api/auth/password-reset", json={"token": token, "password": NEW_PW}).status_code == 400  # single use


def test_recovery_is_silent_for_unknown_revoked_and_unadmitted_accounts(client, outbox):
    unknown = _email()
    revoked = _email(); _active_user(revoked)
    db = SessionLocal(); db.query(AuthWhitelist).filter(AuthWhitelist.email == revoked).first().status = "revoked"; db.commit(); db.close()
    before = len(outbox)
    answers = [client.post("/api/auth/password-recovery", json={"email": e}) for e in (unknown, revoked)]
    assert all(a.status_code == 202 and a.json() == {"status": "received"} for a in answers)
    assert len(outbox) == before


def test_a_newer_reset_request_retires_the_older_link_and_expired_links_fail(client, outbox):
    email = _email(); _active_user(email)
    client.post("/api/auth/password-recovery", json={"email": email}); first = outbox[-1]["url"].split("token=")[1]
    client.post("/api/auth/password-recovery", json={"email": email}); second = outbox[-1]["url"].split("token=")[1]
    assert client.get("/api/auth/password-reset/validate", params={"token": first}).status_code == 400
    assert client.get("/api/auth/password-reset/validate", params={"token": second}).status_code == 200
    from datetime import datetime, timedelta, timezone
    db = SessionLocal()
    row = db.query(AuthPasswordReset).filter(AuthPasswordReset.used_at.is_(None)).order_by(AuthPasswordReset.created_at.desc()).first()
    row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1); db.commit(); db.close()
    assert client.get("/api/auth/password-reset/validate", params={"token": second}).status_code == 400


def test_public_endpoints_are_rate_limited(client, outbox):
    email = _email()
    for _ in range(6):
        client.post("/api/auth/password-recovery", json={"email": email})
    assert client.post("/api/auth/password-recovery", json={"email": email}).status_code == 202  # still generic when throttled
    _active_user(email)
    outbox.clear()
    client.post("/api/auth/password-recovery", json={"email": email})
    assert outbox == []  # throttled: nothing is sent


def test_admin_endpoints_require_an_admin(client):
    assert client.get("/api/auth/access-requests").status_code in (401, 403)
    assert client.post("/api/auth/access-requests/x/approve").status_code in (401, 403)


# --- Operator API (Command Center) --------------------------------------------------------------------------------------
OP_TOKEN = "operator-token-for-tests-0123456789"


@pytest.fixture
def operator(monkeypatch):
    monkeypatch.setenv("OPERATOR_ACCESS_TOKEN_SHA256", hash_token(OP_TOKEN))
    return {"Authorization": f"Bearer {OP_TOKEN}"}


def test_operator_api_is_disabled_without_configuration_and_rejects_wrong_tokens(client, monkeypatch, operator):
    monkeypatch.delenv("OPERATOR_ACCESS_TOKEN_SHA256")
    assert client.get("/api/auth/operator/access-requests", headers=operator).status_code == 404
    monkeypatch.setenv("OPERATOR_ACCESS_TOKEN_SHA256", hash_token(OP_TOKEN))
    assert client.get("/api/auth/operator/access-requests").status_code == 401
    assert client.get("/api/auth/operator/access-requests", headers={"Authorization": "Bearer nope"}).status_code == 401


def test_operator_lists_approves_and_keeps_history(client, outbox, operator):
    email = _email()
    client.post("/api/auth/access-requests", json={"email": email, "display_name": "Ana", "locale": "en"})
    pending = [r for r in client.get("/api/auth/operator/access-requests", params={"status": "pending"}, headers=operator).json() if r["email"] == email]
    assert len(pending) == 1
    done = client.post(f"/api/auth/operator/access-requests/{pending[0]['id']}/approve", headers=operator)
    assert done.status_code == 200 and done.json()["status"] == "approved"
    mail = [m for m in outbox if m["template"] == "access_approved"][-1]
    assert mail["to"] == email and mail["locale"] == "en" and "/activate?token=" in mail["url"]
    history = [r for r in client.get("/api/auth/operator/access-requests", headers=operator).json() if r["email"] == email]
    assert history[0]["status"] == "approved" and history[0]["decided_by"] == "command_center"
    assert client.post(f"/api/auth/operator/access-requests/{pending[0]['id']}/approve", headers=operator).status_code == 404  # already decided
    assert any(i["email"] == email and i["status"] == "pending" for i in client.get("/api/auth/operator/invitations", headers=operator).json())


def test_operator_rejects_and_invites_directly(client, outbox, operator):
    email = _email()
    client.post("/api/auth/access-requests", json={"email": email})
    rid = [r for r in client.get("/api/auth/operator/access-requests", params={"status": "pending"}, headers=operator).json() if r["email"] == email][0]["id"]
    assert client.post(f"/api/auth/operator/access-requests/{rid}/reject", headers=operator).json()["status"] == "rejected"
    assert outbox[-1]["template"] == "access_rejected"
    direct = _email()
    r = client.post("/api/auth/operator/invitations", json={"email": direct, "locale": "es"}, headers=operator)
    assert r.status_code == 200 and r.json()["mail_sent"] is True
    assert outbox[-1]["template"] == "access_approved" and outbox[-1]["to"] == direct
    assert client.post("/api/auth/operator/invitations", json={"email": "not-an-email"}, headers=operator).status_code == 400
