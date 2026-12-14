"""Anclora Identity OIDC relying-party client configuration for PurgeDoc.

Fail-closed feature flag: when ANCLORA_IDENTITY_ENABLED is unset or not
"true", the client is never registered and the routes in
auth/oidc_routes.py return 404. Existing whitelist/password login
(auth/routes.py) is completely unaffected either way — this is an additional
login path, not a replacement, until Toni explicitly decides otherwise.
"""
import os
from authlib.integrations.starlette_client import OAuth

ANCLORA_IDENTITY_ENABLED = os.environ.get("ANCLORA_IDENTITY_ENABLED", "false").strip().lower() == "true"
ANCLORA_IDENTITY_ISSUER_URL = os.environ.get("ANCLORA_IDENTITY_ISSUER_URL", "").rstrip("/")
ANCLORA_IDENTITY_CLIENT_ID = os.environ.get("ANCLORA_IDENTITY_CLIENT_ID", "purgedoc")
ANCLORA_IDENTITY_CLIENT_SECRET = os.environ.get("ANCLORA_IDENTITY_CLIENT_SECRET", "")
ANCLORA_IDENTITY_REDIRECT_URI = os.environ.get("ANCLORA_IDENTITY_REDIRECT_URI", "")
ANCLORA_IDENTITY_POST_LOGIN_REDIRECT = os.environ.get("ANCLORA_IDENTITY_POST_LOGIN_REDIRECT", "/app")
# Public origin of the PurgeDoc web app. The API lives on another host, so redirects that must land in the
# app (errors, link result, RP-initiated logout return) are built from it. First entry of FRONTEND_URL by default.
ANCLORA_IDENTITY_APP_URL = (
    os.environ.get("ANCLORA_IDENTITY_APP_URL")
    or (os.environ.get("CORS_ORIGINS", "").split(",")[0].strip())
    or "http://localhost:3000"
).rstrip("/")


def app_url(path: str) -> str:
    """Absolute URL of a path in the PurgeDoc web app."""
    return f"{ANCLORA_IDENTITY_APP_URL}/{path.lstrip('/')}"


def end_session_url() -> str:
    """OIDC RP-initiated logout URL (same contract as GuestHub, Data Lab, Advisor AI, EnergyScan, Nexus)."""
    from urllib.parse import urlencode
    query = urlencode({"client_id": ANCLORA_IDENTITY_CLIENT_ID, "post_logout_redirect_uri": app_url("/")})
    return f"{ANCLORA_IDENTITY_ISSUER_URL}/session/end?{query}"

oauth = OAuth()

if ANCLORA_IDENTITY_ENABLED:
    if not ANCLORA_IDENTITY_ISSUER_URL or not ANCLORA_IDENTITY_CLIENT_SECRET or not ANCLORA_IDENTITY_REDIRECT_URI:
        raise RuntimeError(
            "ANCLORA_IDENTITY_ENABLED=true requires ANCLORA_IDENTITY_ISSUER_URL, "
            "ANCLORA_IDENTITY_CLIENT_SECRET and ANCLORA_IDENTITY_REDIRECT_URI to be set."
        )
    oauth.register(
        name="anclora_identity",
        client_id=ANCLORA_IDENTITY_CLIENT_ID,
        client_secret=ANCLORA_IDENTITY_CLIENT_SECRET,
        server_metadata_url=f"{ANCLORA_IDENTITY_ISSUER_URL}/.well-known/openid-configuration",
        # Identity requires PKCE for every authorization request; S256 is the only method it accepts.
        client_kwargs={"scope": "openid profile email anclora_platform", "code_challenge_method": "S256"},
    )
