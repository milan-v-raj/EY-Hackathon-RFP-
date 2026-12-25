# backend/routers/bidding_tools.py — Real-World Bid-Desk Tools API (v3.5)
import asyncio
from typing import Any, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from backend.job_manager import get_job
from src.auth import AuthUser, get_current_user, require_roles
from src.bidding_tools import (
    estimate_mto_cable_cost,
    export_prebid_queries_xlsx,
    fill_boq_excel_template,
    generate_prebid_queries,
    simulate_reverse_auction,
)
from src.config import LME_ALUMINIUM_INR_PER_KG, LME_COPPER_INR_PER_KG
from src.db import record_audit_log

router = APIRouter()


class MtoEstimateRequest(BaseModel):
    description: str
    copper_inr_per_kg: float = LME_COPPER_INR_PER_KG
    aluminium_inr_per_kg: float = LME_ALUMINIUM_INR_PER_KG
    length_m: int = Field(default=1000, ge=1)
    margin_pct: float = Field(default=18.0, ge=0.0, le=80.0)
    overrides: Optional[dict[str, Any]] = None


class ReverseAuctionRequest(BaseModel):
    min_margin_pct: float = Field(default=4.0, ge=0.0, le=50.0)
    competitor_l1_incl_gst: Optional[float] = Field(default=None, ge=0.0)
    decrement_pct: float = Field(default=0.5, ge=0.1, le=10.0)
    rounds: int = Field(default=6, ge=1, le=12)


@router.get("/jobs/{job_id}/prebid-queries")
async def get_job_prebid_queries(job_id: str, user: AuthUser = Depends(get_current_user)):
    job = get_job(job_id)
    if not job:
        raise HTTPException(404, f"Job '{job_id}' not found")
    queries = generate_prebid_queries(job.rfp_data, job.selected_sku or [], job.pqr_report)
    return {"job_id": job_id, "count": len(queries), "items": queries}


@router.get("/jobs/{job_id}/export/prebid-queries")
async def export_job_prebid_queries(job_id: str, user: AuthUser = Depends(get_current_user)):
    job = get_job(job_id)
    if not job:
        raise HTTPException(404, f"Job '{job_id}' not found")
    queries = generate_prebid_queries(job.rfp_data, job.selected_sku or [], job.pqr_report)
    loop = asyncio.get_event_loop()
    out_path = await loop.run_in_executor(None, lambda: export_prebid_queries_xlsx(job_id, job.rfp_data, queries))
    record_audit_log(
        user.email,
        user.role,
        "PREBID_QUERIES_EXPORTED",
        "bid_job",
        job_id,
        {"queries_count": len(queries)},
    )
    return FileResponse(
        path=str(out_path),
        filename=out_path.name,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@router.post("/mto/estimate")
async def estimate_mto_cable(req: MtoEstimateRequest, user: AuthUser = Depends(get_current_user)):
    if not req.description.strip():
        raise HTTPException(400, "Cable specification description is required")
    result = estimate_mto_cable_cost(
        description=req.description,
        copper_inr_per_kg=req.copper_inr_per_kg,
        aluminium_inr_per_kg=req.aluminium_inr_per_kg,
        length_m=req.length_m,
        margin_pct=req.margin_pct,
        overrides=req.overrides,
    )
    return result


@router.post("/jobs/{job_id}/ra-simulate")
async def simulate_job_reverse_auction(
    job_id: str,
    req: ReverseAuctionRequest,
    user: AuthUser = Depends(get_current_user),
):
    job = get_job(job_id)
    if not job:
        raise HTTPException(404, f"Job '{job_id}' not found")
    if not job.final_quote:
        raise HTTPException(400, "Commercial quote not available yet for Reverse Auction simulation")
    return simulate_reverse_auction(
        quote=job.final_quote,
        min_margin_pct=req.min_margin_pct,
        competitor_l1_incl_gst=req.competitor_l1_incl_gst,
        decrement_pct=req.decrement_pct,
        rounds=req.rounds,
    )


@router.post("/jobs/{job_id}/fill-boq-template")
async def fill_job_boq_template(
    job_id: str,
    file: UploadFile = File(...),
    user: AuthUser = Depends(require_roles("admin", "commercial", "engineer")),
):
    """Upload an official GePNIC / PSU .xlsx BOQ template and auto-fill quoted unit rates preserving formulas."""
    job = get_job(job_id)
    if not job:
        raise HTTPException(404, f"Job '{job_id}' not found")
    if not job.final_quote:
        raise HTTPException(400, "Job must have a finalized commercial quote before filling a BOQ template")

    filename = file.filename or "BOQ_Template.xlsx"
    if not filename.lower().endswith((".xlsx", ".xlsm")):
        raise HTTPException(400, "Only .xlsx or .xlsm Excel BOQ templates are supported")

    raw_bytes = await file.read()
    loop = asyncio.get_event_loop()
    try:
        filled_bytes, report = await loop.run_in_executor(
            None, lambda: fill_boq_excel_template(raw_bytes, job.final_quote)
        )
    except Exception as exc:
        raise HTTPException(400, f"Could not parse Excel BOQ template: {exc}") from exc

    record_audit_log(
        user.email,
        user.role,
        "BOQ_TEMPLATE_FILLED",
        "bid_job",
        job_id,
        {
            "template_filename": filename,
            "rows_filled": report["rows_filled"],
            "formulas_preserved": report["formulas_preserved"],
        },
    )

    out_name = f"Filled_{filename}"
    return Response(
        content=filled_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="{out_name}"',
            "X-BOQ-Rows-Filled": str(report["rows_filled"]),
            "X-BOQ-Unmatched-Rows": str(report["unmatched_rows"]),
            "X-BOQ-Formulas-Preserved": str(report["formulas_preserved"]),
            "Access-Control-Expose-Headers": "X-BOQ-Rows-Filled, X-BOQ-Unmatched-Rows, X-BOQ-Formulas-Preserved",
        },
    )
