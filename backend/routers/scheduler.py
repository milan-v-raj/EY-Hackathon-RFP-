# backend/routers/scheduler.py — Portal Scheduler & Official Vendor Email-Alert Endpoints
from typing import List, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from src.auth import AuthUser, get_current_user, require_roles
from src.db import list_tender_feed, record_audit_log
from src.email_ingest import parse_vendor_alert_email, poll_imap_inbox
from src.scheduler import scheduler_service

router = APIRouter()


class SchedulerConfigRequest(BaseModel):
    enabled: Optional[bool] = None
    interval_minutes: Optional[int] = None
    portals: Optional[List[str]] = None


class SchedulerTriggerRequest(BaseModel):
    portals: Optional[List[str]] = None


class EmailAlertIngestRequest(BaseModel):
    subject: str
    body: str
    sender: str = "alerts@gem.gov.in"


@router.get("/scheduler/status")
async def get_scheduler_status(user: AuthUser = Depends(get_current_user)):
    return scheduler_service.get_status()


@router.post("/scheduler/config")
async def update_scheduler_config(
    body: SchedulerConfigRequest,
    user: AuthUser = Depends(require_roles("admin", "sales")),
):
    status = scheduler_service.configure(
        enabled=body.enabled,
        interval_minutes=body.interval_minutes,
        portals=body.portals,
    )
    record_audit_log(
        user_email=user.email,
        user_role=user.role,
        action="SCHEDULER_CONFIGURED",
        resource_type="scheduler",
        details=body.model_dump(exclude_none=True),
    )
    return status


@router.post("/scheduler/trigger")
async def trigger_scheduler_now(
    body: Optional[SchedulerTriggerRequest] = None,
    user: AuthUser = Depends(require_roles("admin", "sales")),
):
    portals = body.portals if body else None
    result = await scheduler_service.run_cycle(
        trigger_type="MANUAL",
        portals_override=portals,
        actor_email=user.email,
        actor_role=user.role,
    )
    return {**result, "items": list_tender_feed(limit=30)}


@router.post("/tenders/email-ingest")
async def ingest_vendor_email_alert(
    body: EmailAlertIngestRequest,
    user: AuthUser = Depends(require_roles("admin", "sales", "engineer")),
):
    """
    Webhook / UI endpoint to parse an official GeM, CPPP/NIC, IREPS, or PSU vendor alert
    email directly into the Live Tender Inbox with automatic Corrigendum detection.
    """
    record = parse_vendor_alert_email(
        subject=body.subject,
        body=body.body,
        sender=body.sender,
    )
    record_audit_log(
        user_email=user.email,
        user_role=user.role,
        action="EMAIL_ALERT_INGESTED",
        resource_type="tender",
        resource_id=record["tender_id"],
        details={
            "portal": record["portal"],
            "ref_no": record["ref_no"],
            "corrigendum_detected": record.get("corrigendum_detected", False),
        },
    )
    return {"tender": record, "items": list_tender_feed(limit=30)}


@router.post("/tenders/poll-imap")
async def trigger_imap_poll(user: AuthUser = Depends(require_roles("admin", "sales"))):
    result = poll_imap_inbox()
    return {**result, "items": list_tender_feed(limit=30)}
