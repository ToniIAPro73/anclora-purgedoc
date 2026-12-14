# Anclora PurgeDoc — Closed Access & Whitelist Architecture

## 1. Overview

Anclora PurgeDoc implements a strictly closed access model. Public open registration is disabled, and anonymous usage of processing endpoints is prohibited. User onboarding is gated by an administrative whitelist invitation system with single-use cryptographically secure tokens.

## 2. Route Architecture

| Route | Visibility | Purpose |
|---|---|---|
| `/` | Public | Brand landing page communicating real physical redaction capabilities, local OCR (spa+eng), spaCy NER + regex rules, fail-closed verification, and SHA-256 integrity audits. |
| `/login` | Public | Dedicated email & password authentication surface with show/hide password toggle, visible but disabled social buttons (Google & GitHub), and link to activation. |
| `/activate` | Public (Token Required) | Account activation screen validating invitation token, showing read-only email, and accepting user display name and password (minimum 12 characters). |
| `/app` | Protected | Authenticated PurgeDoc workspace. Unauthenticated visitors are routed to `/login`. Ephemeral sessions and batches are created only upon mounting `/app`. |

## 3. Authentication & Security Specifications

- **Password Hashing**: Argon2id via `argon2-cffi` (`time_cost=2, memory_cost=19456, parallelism=1`).
- **Session Tokens**: JWT access tokens (1 hour TTL) and refresh tokens (7 days TTL) issued via HttpOnly cookies (`access_token`, `refresh_token`).
  - In production (`APP_ENV=production`): `Secure=True; SameSite=None; Path=/` to support cross-subdomain API communication (`purgedoc.anclora.com` -> `api.purgedoc.anclora.com`).
  - In local development: `Secure=False; SameSite=Lax; Path=/`.
- **Active State Validation**: Every authenticated request evaluates both `user.status == 'active'` and `whitelist.status == 'active'` against the database in real time. If an invitation is revoked, active sessions are immediately invalidated regardless of JWT expiration.
- **Audit Logging**: All security actions (`login_succeeded`, `login_failed`, `activation_succeeded`, `activation_rejected`, `whitelist_added`, `whitelist_revoked`, `whitelist_token_rotated`) are logged to `auth_audit_events`.
- **Zero Secret Leakage**: Raw tokens, passwords, and JWTs are never persisted in plain text or returned in listing endpoints. Tokens are stored strictly as SHA-256 hashes (`token_hash`).

## 4. Administrative Whitelist Management

### Environment Configuration
- `AUTH_ADMIN_EMAILS`: Comma-separated list of administrator emails authorized to invoke admin whitelist endpoints.
- `AUTH_WHITELIST_TOKEN_TTL_HOURS`: Invitation token time-to-live (default: 72 hours).
- `AUTH_PASSWORD_MIN_LENGTH`: Minimum password length enforced during activation (default: 12 characters).

### Admin Endpoints
- `POST /api/auth/whitelist`: Create an invitation for an email. Returns single-use raw activation token.
- `GET /api/auth/whitelist`: List whitelist entries. Never exposes token hashes or credentials.
- `POST /api/auth/whitelist/{id}/rotate-token`: Regenerate and re-issue a fresh activation token.
- `POST /api/auth/whitelist/{id}/revoke`: Immediately revoke an invitation and disable any linked user account.

### Operator CLI
An operational CLI is provided at `backend/scripts/manage_whitelist.py` that interfaces directly with backend models:
```bash
# Add new invitation
python backend/scripts/manage_whitelist.py add --email user@example.com

# List invitations
python backend/scripts/manage_whitelist.py list

# Rotate token
python backend/scripts/manage_whitelist.py rotate --target user@example.com

# Revoke access
python backend/scripts/manage_whitelist.py revoke --target user@example.com
```

## 5. Anonymous API Closure & IDOR Hardening

All product endpoints require authenticated user access (`get_current_user_required`):
- `/api/sessions` (creates an ephemeral session bound to the authenticated user ID)
- `/api/documents/*`, `/api/matches/*`, `/api/batches/*`
- `/api/fixtures/*`, `/api/rules/*`, `/api/profiles`

### Object-Level Authorization (IDOR Mitigation)
- Sessions are owned by the creating user (`session_owners` table and in-memory session registry).
- Documents, batches, matches, page images, and downloads verify session ownership.
- Cross-user access attempts result in `404 Not Found` (fail-closed IDOR protection).

## Anclora Identity (additional method, explicit link)

**Pattern:** M3 Invitation Only (today) → M5 SecureFlow entitlement (future: PurgeDoc is the *Protect* stage of the SecureFlow suite, so access will become a SecureFlow entitlement). The invitation (`users` row + active
`auth_whitelist` entry) remains the only admission; subscriptions/entitlements, when they arrive, are decided outside
Identity. Identity is an *additional way to authenticate* an already admitted account.

- **Explicit link only.** A signed-in user links from the user menu (`POST /api/auth/anclora-identity/link`); Identity
  asks for its credentials again (`prompt=login`) and the callback stores `users.identity_sub` for **that** account. A
  subject already linked elsewhere, or an account already linked to another subject, is refused.
- **Never by e-mail.** Sign-in by Identity looks the account up by `identity_sub` only. An Identity whose e-mail equals an
  account's e-mail is refused (`not_linked`); nothing is created, granted or linked.
- **Admission re-checked on every sign-in** (active user + active whitelist): revoking the invitation locks this path too.
- **Unlink** (`DELETE .../link`) is refused when it would remove the last access method (no local password).
- **RP-initiated logout.** Sessions opened through Identity (httpOnly `auth_method=identity` cookie) end the central
  Identity session on logout (`identity_logout_url` in the logout response).
- **Reversible.** `ANCLORA_IDENTITY_ENABLED` fails closed: every Identity route answers 404 and the app hides all Identity UI
  (the web app asks `GET /api/auth/anclora-identity/status`, so no frontend rebuild is needed). No schema change beyond
  `0003_add_identity_sub`; unlinking or switching the flag off restores the pre-Identity behaviour exactly.
- **QA:** `backend/scripts/provision_qa_identity_users.py` creates synthetic `qa.purgedoc*@anclora.local` accounts; the
  cross-application suite lives in `anclora-identity/qa` (`PURGEDOC`).

Runtime configuration (VPS `purgedoc.env`): `ANCLORA_IDENTITY_ENABLED`, `ANCLORA_IDENTITY_ISSUER_URL`,
`ANCLORA_IDENTITY_CLIENT_ID=purgedoc`, `ANCLORA_IDENTITY_CLIENT_SECRET`, `ANCLORA_IDENTITY_REDIRECT_URI`
(`https://api.purgedoc.anclora.com/api/auth/anclora-identity/callback`), `ANCLORA_IDENTITY_SESSION_SECRET`,

`ANCLORA_IDENTITY_APP_URL` (`https://purgedoc.anclora.com`).
