#!/usr/bin/env python3
"""Operator script: create a synthetic PurgeDoc QA account (user + ACTIVE whitelist entry) for Anclora Identity QA.

    DATABASE_URL='<direct URL>' QA_USER_PASSWORD='<12+ chars>' python scripts/provision_qa_identity_users.py \\
        --email qa.purgedoc.a@anclora.local --name "QA PurgeDoc A" \\
        --operator "<who runs this and why>" --target-endpoint ep-...

Safety: only `qa.purgedoc*@anclora.local` e-mails are accepted (it can never touch or shadow a real person nor an
administrator); DATABASE_URL must be set explicitly and its host must start with --target-endpoint; the password is read
from the environment (never an argument) and never printed. Idempotent: an existing account is reported, never
modified. The account has no Identity link: linking is done by the account itself through the product (explicit link).
"""
from __future__ import annotations

import argparse
import os
import re
import sys
import uuid
from datetime import datetime, timezone
from urllib.parse import urlparse

sys.path.insert(0, ".")  # run from the repository root: python backend/scripts/provision_qa_identity_users.py

QA_EMAIL = re.compile(r"^qa\.purgedoc[a-z0-9.]*@anclora\.local$")


class Refused(Exception):
    pass


def check_target(database_url: str | None, endpoint: str) -> None:
    if not database_url:
        raise Refused("DATABASE_URL must be set explicitly in the shell")
    host = urlparse(database_url).hostname or ""
    if not re.fullmatch(r"ep-[a-z0-9-]+", endpoint) or not (host.startswith(f"{endpoint}.") or host.startswith(f"{endpoint}-pooler.")):
        raise Refused("DATABASE_URL host does not match --target-endpoint")


def provision(db, email: str, name: str, password: str, operator: str) -> dict:
    from backend.auth.models import UserRow as User, AuthWhitelistRow as AuthWhitelist, AuthAuditEventRow as AuthAuditEvent
    from backend.auth.security import hash_password, get_admin_emails

    email = email.strip().lower()
    if not QA_EMAIL.fullmatch(email):
        raise Refused("only qa.purgedoc*@anclora.local e-mails are allowed")
    if email in get_admin_emails():
        raise Refused("administrator accounts are never provisioned by this script")
    if len(password) < 12:
        raise Refused("QA_USER_PASSWORD must hold at least 12 characters")
    existing = db.query(User).filter(User.email == email).first()
    if existing:
        return {"outcome": "ALREADY_EXISTS", "userId": existing.id, "status": existing.status}
    user = User(id=str(uuid.uuid4()), email=email, password_hash=hash_password(password), display_name=name, status="active")
    db.add(user)
    db.flush()
    db.add(AuthWhitelist(id=str(uuid.uuid4()), email=email, status="active", user_id=user.id, created_by="qa-provision", activated_at=datetime.now(timezone.utc)))
    db.add(AuthAuditEvent(event="qa_user_provisioned", email=email, user_id=user.id, metadata_json={"operator": operator}))
    db.commit()
    return {"outcome": "CREATED", "userId": user.id}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--email", required=True)
    ap.add_argument("--name", required=True)
    ap.add_argument("--operator", required=True)
    ap.add_argument("--target-endpoint", required=True)
    args = ap.parse_args(argv)
    try:
        # Checked before the ORM is imported: backend/auth/database.py reads DATABASE_URL at import time.
        check_target(os.environ.get("DATABASE_URL"), args.target_endpoint)
        from backend.auth.database import SessionLocal
        password = os.environ.get("QA_USER_PASSWORD", "")
        db = SessionLocal()
        try:
            result = provision(db, args.email, args.name, password, args.operator)
        finally:
            db.close()
    except Refused as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2
    print({"targetEndpoint": args.target_endpoint, **result})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
