from datetime import datetime
from typing import Optional

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Index, Integer, String, Table, false, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base, SoftDeleteMixin, TimestampMixin

role_permissions = Table(
    "role_permissions",
    Base.metadata,
    Column("role_id", ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True),
    Column("permission_id", ForeignKey("permissions.id", ondelete="CASCADE"), primary_key=True),
)

# Branches a user covers besides the home branch (users.branch_id), e.g. a Maker who looks after two branches.
user_branches = Table(
    "user_branches",
    Base.metadata,
    Column("user_id", ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("branch_id", ForeignKey("branches.id", ondelete="CASCADE"), primary_key=True),
)


class Role(Base, TimestampMixin):
    __tablename__ = "roles"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(30), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str] = mapped_column(String(200), nullable=False, default="", server_default="")
    # Users of a branch-restricted role see and create data of their own branch only.
    branch_restricted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    permissions: Mapped[list["Permission"]] = relationship(secondary=role_permissions, lazy="selectin")


class Permission(Base, TimestampMixin):
    __tablename__ = "permissions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(60), unique=True, nullable=False)
    description: Mapped[str] = mapped_column(String(200), nullable=False, default="")


class User(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(60), unique=True, nullable=False, index=True)
    full_name: Mapped[str] = mapped_column(String(150), nullable=False)
    # Login ID. Stored lower-case; unique (NULL only for legacy rows, which cannot sign in).
    email: Mapped[Optional[str]] = mapped_column(String(150), unique=True, index=True)
    employee_code: Mapped[Optional[str]] = mapped_column(String(30), unique=True)
    designation: Mapped[Optional[str]] = mapped_column(String(100))
    password_hash: Mapped[str] = mapped_column(String(200), nullable=False)
    role_id: Mapped[int] = mapped_column(ForeignKey("roles.id"), nullable=False, index=True)
    branch_id: Mapped[Optional[int]] = mapped_column(ForeignKey("branches.id"), index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    failed_login_attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    locked_until: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    password_changed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    last_login_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    active_session_id: Mapped[Optional[str]] = mapped_column(String(32))
    session_expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    # Sign-in tokens issued before this moment are refused: set by a password reset, which ends every session.
    tokens_valid_after: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    # Invited and not yet signed in: the user sets the first password through the emailed invitation link.
    activation_pending: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false(), nullable=False)

    role: Mapped[Role] = relationship(lazy="joined")
    branch = relationship("Branch", lazy="joined")   # home branch; None = head office
    additional_branches = relationship("Branch", secondary=user_branches, lazy="selectin", order_by="Branch.code")

    @property
    def permission_codes(self) -> set[str]:
        return {p.code for p in self.role.permissions}

    @property
    def all_branches(self) -> list:
        """Home branch first, then the additional ones."""
        home = [self.branch] if self.branch else []
        return home + [b for b in self.additional_branches if b.id != self.branch_id]

    @property
    def branch_ids(self) -> list[int]:
        """Every branch whose data a branch-restricted user may see and work on."""
        return [b.id for b in self.all_branches]


class PasswordResetToken(Base):
    """One emailed one-time link: a password reset, or an invitation to set the first password.
    Only the SHA-256 of the secret is stored, so the table cannot be used to sign in or reset."""
    __tablename__ = "password_reset_tokens"
    __table_args__ = (Index("ix_reset_user_purpose_created", "user_id", "purpose", "created_at"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    purpose: Mapped[str] = mapped_column(String(10), nullable=False, default="RESET", server_default="RESET")  # RESET | INVITE
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))  # used, or replaced by a newer link
    requested_ip: Mapped[Optional[str]] = mapped_column(String(45))


class AccessRequest(Base):
    """A new joiner's request for a login, made from the sign-in page. No account exists until an administrator
    approves it and chooses the role and branch; the requester never picks a role."""
    __tablename__ = "access_requests"
    __table_args__ = (Index("ix_access_request_ip_created", "requested_ip", "created_at"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    full_name: Mapped[str] = mapped_column(String(150), nullable=False)
    email: Mapped[str] = mapped_column(String(150), nullable=False, index=True)
    employee_code: Mapped[Optional[str]] = mapped_column(String(30))
    designation: Mapped[Optional[str]] = mapped_column(String(100))
    branch_text: Mapped[Optional[str]] = mapped_column(String(100))   # as typed; the approver picks the real branch
    note: Mapped[Optional[str]] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="PENDING", index=True)  # PENDING|APPROVED|REJECTED
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    requested_ip: Mapped[Optional[str]] = mapped_column(String(45))
    decided_by_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    decided_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    decision_reason: Mapped[Optional[str]] = mapped_column(String(300))
    user_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))   # the account created on approval

    decided_by = relationship("User", foreign_keys=[decided_by_id], lazy="joined")
