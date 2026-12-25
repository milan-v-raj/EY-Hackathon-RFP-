# backend/routers/auth.py — Login, Session Info, RBAC Directory & Audit Log Endpoints
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from src.auth import AuthUser, authenticate_user, get_current_user, issue_token_for_user
from src.db import list_audit_logs, list_users, record_audit_log

router = APIRouter()


class LoginRequest(BaseModel):
    email: str
    password: str


@router.post("/auth/login")
async def login(body: LoginRequest):
    user = authenticate_user(body.email, body.password)
    if not user:
        record_audit_log(
            user_email=body.email,
            user_role="unknown",
            action="LOGIN_FAILED",
            resource_type="auth",
            details={"reason": "Invalid credentials"},
        )
        raise HTTPException(status_code=401, detail="Invalid email or password")

    token = issue_token_for_user(user)
    record_audit_log(
        user_email=user.email,
        user_role=user.role,
        action="LOGIN_SUCCESS",
        resource_type="auth",
        resource_id=user.user_id,
    )
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": user.to_dict(),
    }


@router.get("/auth/me")
async def get_me(user: AuthUser = Depends(get_current_user)):
    return {"user": user.to_dict()}


@router.get("/auth/users")
async def get_users_directory(user: AuthUser = Depends(get_current_user)):
    return {"items": list_users(), "current_role": user.role}


@router.get("/audit-logs")
async def get_audit_trail(
    limit: int = 50,
    action: Optional[str] = None,
    user: AuthUser = Depends(get_current_user),
):
    return {"items": list_audit_logs(limit=limit, action=action), "viewer_role": user.role}
