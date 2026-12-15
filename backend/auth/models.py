import uuid
from datetime import datetime, timezone
from typing import Optional, Any
from sqlalchemy import Column, String, DateTime, ForeignKey, JSON
from sqlalchemy.orm import declarative_base, relationship

AuthBase = declarative_base()


class UserRow(AuthBase):
    __tablename__ = "users"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    email = Column(String(255), unique=True, nullable=False, index=True)
    password_hash = Column(String(255), nullable=False)
    display_name = Column(String(255), nullable=True)
    status = Column(String(20), nullable=False, default="active", server_default="active")  # active | disabled
    # Anclora Identity `sub` claim once this local account has completed an
    # OIDC login. Nullable: password-only accounts (pre-Wave-1, or never
    # linked) keep working unchanged. Linking never creates a new user row —
    # see backend/auth/oidc_routes.py — it only annotates an existing,
    # whitelist-provisioned one.
    identity_sub = Column(String(255), unique=True, nullable=True, index=True)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)
    updated_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc), nullable=False)

    whitelist_entry = relationship("AuthWhitelistRow", back_populates="user", uselist=False)
    owned_sessions = relationship("SessionOwnerRow", back_populates="user", cascade="all, delete-orphan")


class AuthWhitelistRow(AuthBase):
    __tablename__ = "auth_whitelist"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    email = Column(String(255), unique=True, nullable=False, index=True)
    status = Column(String(20), nullable=False, default="pending", index=True)  # pending | active | revoked
    token_hash = Column(String(64), unique=True, nullable=True)  # SHA-256 hex
    expires_at = Column(DateTime(timezone=True), nullable=True, index=True)
    activated_at = Column(DateTime(timezone=True), nullable=True)
    revoked_at = Column(DateTime(timezone=True), nullable=True)
    user_id = Column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, unique=True, index=True)
    created_by = Column(String(255), nullable=False)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)
    updated_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc), nullable=False)

    user = relationship("UserRow", back_populates="whitelist_entry")


class AuthAuditEventRow(AuthBase):
    __tablename__ = "auth_audit_events"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    event = Column(String(50), nullable=False, index=True)
    email = Column(String(255), nullable=True, index=True)
    user_id = Column(String(36), nullable=True, index=True)
    metadata_json = Column(JSON, nullable=True)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False, index=True)


class SessionOwnerRow(AuthBase):
    __tablename__ = "session_owners"

    session_id = Column(String(128), primary_key=True)
    user_id = Column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)

    user = relationship("UserRow", back_populates="owned_sessions")


class AuthAccessRequest(AuthBase):
    """A person asking for admission. Approval creates the usual whitelist invitation; it never admits by itself."""
    __tablename__ = "auth_access_requests"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    email = Column(String(255), nullable=False, index=True)
    display_name = Column(String(160), nullable=True)
    message = Column(String(1000), nullable=True)
    locale = Column(String(5), nullable=False, default="es")
    status = Column(String(20), nullable=False, default="pending", index=True)  # pending | approved | rejected
    decided_by = Column(String(255), nullable=True)
    decided_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)


class AuthPasswordReset(AuthBase):
    """Single-use, short-lived password reset token (only its SHA-256 is stored)."""
    __tablename__ = "auth_password_resets"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    token_hash = Column(String(64), unique=True, nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    used_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)
