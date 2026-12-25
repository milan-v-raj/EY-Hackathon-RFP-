# src/auth.py — JWT Authentication & Role-Based Access Control (RBAC)
from dataclasses import dataclass
from typing import Callable, Optional

from fastapi import Depends, HTTPException, Request

from src.config import AUTH_REQUIRED
from src.db import get_user_by_email, record_audit_log
from src.security import create_access_token, decode_access_token, verify_password

ROLE_PERMISSIONS: dict[str, dict[str, bool]] = {
    "admin": {
        "can_discover": True,
        "can_approve_hitl": True,
        "can_reprice": True,
        "can_manage_vault": True,
        "can_trigger_scheduler": True,
        "can_view_audit": True,
    },
    "sales": {
        "can_discover": True,
        "can_approve_hitl": False,
        "can_reprice": False,
        "can_manage_vault": False,
        "can_trigger_scheduler": True,
        "can_view_audit": True,
    },
    "engineer": {
        "can_discover": True,
        "can_approve_hitl": True,
        "can_reprice": False,
        "can_manage_vault": True,
        "can_trigger_scheduler": False,
        "can_view_audit": True,
    },
    "commercial": {
        "can_discover": True,
        "can_approve_hitl": False,
        "can_reprice": True,
        "can_manage_vault": False,
        "can_trigger_scheduler": False,
        "can_view_audit": True,
    },
}


@dataclass
class AuthUser:
    user_id: str
    email: str
    full_name: str
    role: str

    def to_dict(self) -> dict:
        return {
            "user_id": self.user_id,
            "email": self.email,
            "full_name": self.full_name,
            "role": self.role,
            "permissions": ROLE_PERMISSIONS.get(self.role, ROLE_PERMISSIONS["sales"]),
        }


def authenticate_user(email: str, password: str) -> Optional[AuthUser]:
    row = get_user_by_email(email)
    if not row or not row.get("is_active"):
        return None
    if not verify_password(password, row["password_hash"]):
        return None
    return AuthUser(
        user_id=row["user_id"],
        email=row["email"],
        full_name=row["full_name"],
        role=row["role"],
    )


def issue_token_for_user(user: AuthUser) -> str:
    return create_access_token({
        "sub": user.user_id,
        "email": user.email,
        "full_name": user.full_name,
        "role": user.role,
    })


def _extract_token(request: Request) -> Optional[str]:
    auth_header = request.headers.get("Authorization") or ""
    if auth_header.lower().startswith("bearer "):
        return auth_header[7:].strip()
    # Support ?token= for browser EventSource SSE streams and direct file download anchors
    q_token = request.query_params.get("token")
    if q_token:
        return q_token.strip()
    return None


def get_current_user(request: Request) -> AuthUser:
    token = _extract_token(request)
    if token:
        payload = decode_access_token(token)
        if not payload:
            raise HTTPException(status_code=401, detail="Invalid or expired session token. Please sign in again.")
        return AuthUser(
            user_id=str(payload.get("sub") or ""),
            email=str(payload.get("email") or ""),
            full_name=str(payload.get("full_name") or ""),
            role=str(payload.get("role") or "sales"),
        )

    if not AUTH_REQUIRED:
        return AuthUser(
            user_id="usr_admin",
            email="admin@bidops.local",
            full_name="Local Admin (Auth Bypass)",
            role="admin",
        )

    raise HTTPException(status_code=401, detail="Authentication required. Sign in with your Bid Desk role.")


def get_optional_user(request: Request) -> AuthUser:
    token = _extract_token(request)
    if token:
        payload = decode_access_token(token)
        if payload:
            return AuthUser(
                user_id=str(payload.get("sub") or ""),
                email=str(payload.get("email") or ""),
                full_name=str(payload.get("full_name") or ""),
                role=str(payload.get("role") or "sales"),
            )
    return AuthUser(
        user_id="anonymous",
        email="anonymous@local",
        full_name="Guest",
        role="sales",
    )


def require_roles(*allowed_roles: str) -> Callable:
    allowed = set(allowed_roles)

    def _checker(user: AuthUser = Depends(get_current_user)) -> AuthUser:
        if user.role not in allowed:
            record_audit_log(
                user_email=user.email,
                user_role=user.role,
                action="RBAC_DENIED",
                resource_type="endpoint",
                details={"required_roles": sorted(allowed)},
            )
            raise HTTPException(
                status_code=403,
                detail=(
                    f"Access denied for role '{user.role}'. "
                    f"This operation requires role: {', '.join(sorted(allowed))}."
                ),
            )
        return user

    return _checker
