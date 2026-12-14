"""Anclora Identity in PurgeDoc: explicit link only, never by e-mail; reversible; admission re-checked."""
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.middleware.sessions import SessionMiddleware

from backend.auth import oidc
from backend.auth.security import hash_password
from backend.auth.database import SessionLocal, engine
from backend.auth.models import UserRow as User, AuthWhitelistRow as AuthWhitelist, AuthBase
from backend.auth.oidc_routes import router as identity_router
from backend.auth.routes import router as auth_router

AuthBase.metadata.create_all(bind=engine)  # throw-away test database; never the production one

PW = "CorrectHorseBattery1!"


class FakeClient:
    """Stands in for the authlib client: no network, claims are chosen by the test."""
    claims = {}

    async def create_authorization_url(self, redirect_uri, **kw):
        return {"url": f"https://identity.example/auth?prompt={kw.get('prompt', '')}", "state": "s"}

    async def save_authorize_data(self, request, **kw):
        request.session["_state_"] = kw

    async def authorize_redirect(self, request, redirect_uri, **kw):
        from fastapi.responses import RedirectResponse
        return RedirectResponse("https://identity.example/auth")

    async def userinfo(self, token=None):
        return dict(FakeClient.claims)

    async def authorize_access_token(self, request):
        # authlib validates the ID token and hands back the verified claims as `userinfo`
        return {"id_token": "x", "userinfo": {"sub": FakeClient.claims.get("sub")}}


@pytest.fixture
def app_client(monkeypatch):
    monkeypatch.setattr(oidc, "ANCLORA_IDENTITY_ENABLED", True)
    monkeypatch.setattr(oidc, "ANCLORA_IDENTITY_ISSUER_URL", "https://identity.example")
    monkeypatch.setattr(oidc, "ANCLORA_IDENTITY_APP_URL", "https://app.example")
    monkeypatch.setattr(oidc.oauth, "anclora_identity", FakeClient(), raising=False)
    app = FastAPI()
    app.add_middleware(SessionMiddleware, secret_key="t" * 40, session_cookie="hs")
    app.include_router(auth_router, prefix="/api")
    app.include_router(identity_router, prefix="/api")
    return TestClient(app, follow_redirects=False)


def make_user(active=True, whitelisted=True):
    db = SessionLocal()
    try:
        email = f"idl_{uuid.uuid4().hex[:8]}@anclora.test"
        u = User(id=str(uuid.uuid4()), email=email, password_hash=hash_password(PW), display_name="T", status="active" if active else "disabled")
        db.add(u); db.flush()
        if whitelisted:
            db.add(AuthWhitelist(id=str(uuid.uuid4()), email=email, status="active", user_id=u.id, created_by="t", activated_at=datetime.now(timezone.utc)))
        db.commit()
        return email, u.id
    finally:
        db.close()


def sub_of(user_id):
    db = SessionLocal()
    try:
        return db.query(User).filter(User.id == user_id).first().identity_sub
    finally:
        db.close()


def sign_in(client, email):
    assert client.post("/api/auth/login", json={"email": email, "password": PW}).status_code == 200


def complete_link(client, sub, email_verified=True, email="whatever@else.test"):
    FakeClient.claims = {"sub": sub, "email": email, "email_verified": email_verified}
    return client.get("/api/auth/anclora-identity/callback")


def test_disabled_flag_answers_404(monkeypatch, app_client):
    monkeypatch.setattr(oidc, "ANCLORA_IDENTITY_ENABLED", False)
    assert app_client.get("/api/auth/anclora-identity/status").status_code == 404
    assert app_client.get("/api/auth/anclora-identity/login").status_code == 404


def test_link_requires_a_session(app_client):
    assert app_client.post("/api/auth/anclora-identity/link").status_code == 401


def test_explicit_link_then_sign_in_by_subject_only(app_client):
    email, uid = make_user()
    sign_in(app_client, email)
    r = app_client.post("/api/auth/anclora-identity/link")
    assert r.status_code == 200 and "prompt=login" in r.json()["redirect_url"]
    sub = f"sub-{uuid.uuid4().hex}"
    done = complete_link(app_client, sub)  # the Identity e-mail deliberately differs from the account e-mail
    assert done.status_code == 302 and done.headers["location"].endswith("/app?identity=linked")
    assert sub_of(uid) == sub

    fresh = TestClient(app_client.app, follow_redirects=False)
    fresh.get("/api/auth/anclora-identity/login")
    FakeClient.claims = {"sub": sub, "email": "other@x.test", "email_verified": True}
    ok = fresh.get("/api/auth/anclora-identity/callback")
    assert ok.status_code == 302 and "access_token" in ok.headers.get("set-cookie", "")
    assert "auth_method=identity" in ok.headers.get("set-cookie", "")


def test_identity_with_matching_email_is_never_linked_automatically(app_client):
    email, uid = make_user()
    app_client.get("/api/auth/anclora-identity/login")
    FakeClient.claims = {"sub": f"sub-{uuid.uuid4().hex}", "email": email, "email_verified": True}  # SAME e-mail as the account
    r = app_client.get("/api/auth/anclora-identity/callback")
    assert r.headers["location"].endswith("/login?identity=not_linked")
    assert "access_token" not in r.headers.get("set-cookie", "")
    assert sub_of(uid) is None


def test_unknown_identity_creates_nothing(app_client):
    db = SessionLocal(); before = db.query(User).count(); db.close()
    app_client.get("/api/auth/anclora-identity/login")
    FakeClient.claims = {"sub": f"sub-{uuid.uuid4().hex}", "email": "new@person.test", "email_verified": True}
    r = app_client.get("/api/auth/anclora-identity/callback")
    assert r.headers["location"].endswith("not_linked")
    db = SessionLocal(); after = db.query(User).count(); db.close()
    assert after == before


def test_unverified_identity_email_is_refused(app_client):
    app_client.get("/api/auth/anclora-identity/login")
    FakeClient.claims = {"sub": "s-unverified", "email": "a@b.test", "email_verified": False}
    assert app_client.get("/api/auth/anclora-identity/callback").headers["location"].endswith("email_unverified")


def test_subject_already_linked_to_another_account_is_refused(app_client):
    e1, u1 = make_user(); e2, u2 = make_user()
    sub = f"sub-{uuid.uuid4().hex}"
    sign_in(app_client, e1); app_client.post("/api/auth/anclora-identity/link"); complete_link(app_client, sub)
    other = TestClient(app_client.app, follow_redirects=False)
    sign_in(other, e2); other.post("/api/auth/anclora-identity/link")
    r = complete_link(other, sub)
    assert r.headers["location"].endswith("subject_in_use") and sub_of(u2) is None and sub_of(u1) == sub


def test_link_completed_by_a_different_session_is_refused(app_client):
    e1, u1 = make_user(); e2, _ = make_user()
    sign_in(app_client, e1); app_client.post("/api/auth/anclora-identity/link")
    app_client.post("/api/auth/logout"); sign_in(app_client, e2)  # the session changed while the link was in flight
    r = complete_link(app_client, f"sub-{uuid.uuid4().hex}")
    assert r.headers["location"].endswith("session_changed") and sub_of(u1) is None


def test_revoked_admission_locks_the_identity_path(app_client):
    email, uid = make_user()
    sign_in(app_client, email); app_client.post("/api/auth/anclora-identity/link")
    sub = f"sub-{uuid.uuid4().hex}"; complete_link(app_client, sub)
    db = SessionLocal(); db.query(AuthWhitelist).filter(AuthWhitelist.email == email).update({"status": "revoked"}); db.commit(); db.close()
    fresh = TestClient(app_client.app, follow_redirects=False); fresh.get("/api/auth/anclora-identity/login")
    FakeClient.claims = {"sub": sub, "email": email, "email_verified": True}
    r = fresh.get("/api/auth/anclora-identity/callback")
    assert r.headers["location"].endswith("access_denied") and "access_token" not in r.headers.get("set-cookie", "")


def test_unlink_is_reversible_and_keeps_password_access(app_client):
    email, uid = make_user()
    sign_in(app_client, email); app_client.post("/api/auth/anclora-identity/link"); complete_link(app_client, f"sub-{uuid.uuid4().hex}")
    assert app_client.get("/api/auth/anclora-identity/link").json()["linked"] is True
    assert app_client.delete("/api/auth/anclora-identity/link").json() == {"linked": False}
    assert sub_of(uid) is None
    sign_in(TestClient(app_client.app, follow_redirects=False), email)  # password still works


def test_last_access_method_cannot_be_unlinked(app_client):
    email, uid = make_user()
    sign_in(app_client, email); app_client.post("/api/auth/anclora-identity/link"); complete_link(app_client, f"sub-{uuid.uuid4().hex}")
    db = SessionLocal(); db.query(User).filter(User.id == uid).update({"password_hash": ""}); db.commit(); db.close()
    r = app_client.delete("/api/auth/anclora-identity/link")
    assert r.status_code == 409 and sub_of(uid) is not None


def test_logout_returns_the_central_end_session_url_only_for_identity_sessions(app_client):
    email, _ = make_user()
    login = app_client.post("/api/auth/login", json={"email": email, "password": PW})
    assert 'auth_method="";' in login.headers.get("set-cookie", "") or "auth_method=;" in login.headers.get("set-cookie", "")  # a password sign-in clears the marker
    plain = TestClient(app_client.app, follow_redirects=False)
    sign_in(plain, email)
    assert plain.post("/api/auth/logout").json()["identity_logout_url"] is None
    via_identity = TestClient(app_client.app, follow_redirects=False, cookies={"auth_method": "identity"})
    sign_in(via_identity, email)  # sign_in clears it, so send the marker explicitly on the logout request
    url = via_identity.post("/api/auth/logout", headers={"cookie": "auth_method=identity"}).json()["identity_logout_url"]
    assert url.startswith("https://identity.example/session/end?client_id=purgedoc") and "post_logout_redirect_uri=https%3A%2F%2Fapp.example%2F" in url


def test_oidc_client_always_sends_pkce_s256(monkeypatch):
    """Identity refuses authorization requests without PKCE (invalid_request); the client must register S256."""
    import importlib
    monkeypatch.setenv("ANCLORA_IDENTITY_ENABLED", "true")
    monkeypatch.setenv("ANCLORA_IDENTITY_ISSUER_URL", "https://identity.example")
    monkeypatch.setenv("ANCLORA_IDENTITY_CLIENT_SECRET", "s" * 24)
    monkeypatch.setenv("ANCLORA_IDENTITY_REDIRECT_URI", "https://api.example/api/auth/anclora-identity/callback")
    reloaded = importlib.reload(oidc)
    try:
        assert reloaded.oauth.anclora_identity.client_kwargs["code_challenge_method"] == "S256"
    finally:
        monkeypatch.undo()
        importlib.reload(oidc)


def test_a_token_without_verified_claims_is_refused(app_client, monkeypatch):
    async def no_claims(self, request):
        return {"access_token": "a"}
    monkeypatch.setattr(FakeClient, "authorize_access_token", no_claims)
    app_client.get("/api/auth/anclora-identity/login")
    assert app_client.get("/api/auth/anclora-identity/callback").headers["location"].endswith("invalid_token")


def test_userinfo_for_a_different_subject_is_refused(app_client, monkeypatch):
    async def other(self, token=None):
        return {"sub": "someone-else", "email_verified": True}
    monkeypatch.setattr(FakeClient, "userinfo", other)
    app_client.get("/api/auth/anclora-identity/login")
    FakeClient.claims = {"sub": "s1", "email_verified": True}
    assert app_client.get("/api/auth/anclora-identity/callback").headers["location"].endswith("invalid_token")
