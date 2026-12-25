# backend/routers/verification.py — Golden Benchmark, Rejected-Listings Audit & Lifecycle Re-Verifier API
from fastapi import APIRouter, Depends

from src.auth import AuthUser, get_current_user, require_roles
from src.db import (
    list_rejected_tenders,
    list_tender_feed,
    record_audit_log,
    reverify_tender_lifecycles,
)
from src.golden_benchmark import run_golden_benchmark

router = APIRouter()


@router.get("/verification/benchmark")
async def get_golden_benchmark(user: AuthUser = Depends(get_current_user)):
    """Run the 14-case Golden Engineering, Semantic GTP & BOQ Completeness Benchmark."""
    result = run_golden_benchmark()
    return result


@router.post("/verification/benchmark")
async def trigger_golden_benchmark(user: AuthUser = Depends(get_current_user)):
    result = run_golden_benchmark()
    record_audit_log(
        user_email=user.email,
        user_role=user.role,
        action="GOLDEN_BENCHMARK_RUN",
        resource_type="verification",
        details=result["summary"],
    )
    return result


@router.get("/verification/rejected-tenders")
async def get_rejected_tenders(limit: int = 30, user: AuthUser = Depends(get_current_user)):
    """Inspect excluded non-cable portal listings to audit false negatives."""
    return {"items": list_rejected_tenders(limit=limit)}


@router.post("/verification/reverify-tenders")
async def trigger_tender_lifecycle_reverification(
    user: AuthUser = Depends(require_roles("admin", "sales", "engineer")),
):
    archived_now = reverify_tender_lifecycles()
    active_items = list_tender_feed(limit=100, active_only=True)
    all_items = list_tender_feed(limit=100, active_only=False)
    record_audit_log(
        user_email=user.email,
        user_role=user.role,
        action="TENDER_LIFECYCLE_VERIFIED",
        resource_type="tender_feed",
        details={
            "newly_archived": archived_now,
            "active_count": len(active_items),
            "archived_count": max(0, len(all_items) - len(active_items)),
        },
    )
    return {
        "newly_archived": archived_now,
        "active_count": len(active_items),
        "archived_count": max(0, len(all_items) - len(active_items)),
        "items": active_items,
    }
