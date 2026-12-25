# backend/routers/jobs.py — RBAC-Protected REST, Multi-Worker SSE, Reprice & Bid Export Routes
import asyncio
import logging
import uuid
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from sse_starlette.sse import EventSourceResponse

from backend.job_manager import (
    create_job,
    get_job,
    reprice_job_sync,
    resume_pipeline,
    start_pipeline,
)
from backend.models import (
    CreateJobRequest,
    DiscoverRequest,
    DiscoverResponse,
    JobStatus,
    JobStatusResponse,
    ProposalResult,
    RepriceRequest,
    ResumeRequest,
    TenderCandidate,
    UploadRfpResponse,
)
from src.auth import AuthUser, get_current_user, require_roles
from src.config import DOWNLOADS_PATH
from src.db import (
    get_db_backend_name,
    get_tender_by_id,
    list_all_skus,
    list_certificates,
    list_recent_jobs,
    list_tender_feed,
    record_audit_log,
)
from src.event_bus import event_bus
from src.export_service import (
    generate_excel_bid_package,
    generate_submission_zip,
    generate_word_proposal,
)
from src.pqr_agent import PQREligibilityAgent
from src.scheduler import scheduler_service

router = APIRouter()
logger = logging.getLogger(__name__)

ALLOWED_UPLOAD_EXTS = {".pdf", ".xlsx", ".xlsm", ".docx", ".zip"}


# ── System Status & Observability (Option 9) ─────────────────────────────────

@router.get("/system/status")
async def get_system_status(user: AuthUser = Depends(get_current_user)):
    certs = list_certificates()
    expiring = [c for c in certs if c.get("computed_status") in ("EXPIRING_SOON", "EXPIRED")]
    return {
        "db_backend": get_db_backend_name(),
        "event_bus": event_bus.backend_name,
        "scheduler": {
            "enabled": scheduler_service.enabled,
            "interval_minutes": scheduler_service.interval_minutes,
            "last_run_at": scheduler_service.last_run_at,
            "next_run_at": scheduler_service.next_run_at,
            "imap_configured": scheduler_service.get_status()["imap_configured"],
        },
        "counts": {
            "skus": len(list_all_skus()),
            "tenders": len(list_tender_feed(limit=100)),
            "jobs": len(list_recent_jobs(limit=100)),
            "certificates": len(certs),
            "expiring_certificates": len(expiring),
        },
        "current_user": user.to_dict(),
    }


# ── Product Catalog & Live Tender Inbox ──────────────────────────────────────

@router.get("/catalog")
async def get_product_catalog(user: AuthUser = Depends(get_current_user)):
    return {"items": list_all_skus()}


@router.get("/tenders")
async def get_tender_inbox(
    portal: str | None = None,
    limit: int = 30,
    active_only: bool = True,
    user: AuthUser = Depends(get_current_user),
):
    return {"items": list_tender_feed(limit=limit, portal=portal, active_only=active_only)}


@router.post("/tenders/refresh")
async def refresh_tender_inbox(
    portals: list[str] | None = None,
    user: AuthUser = Depends(require_roles("admin", "sales")),
):
    result = await scheduler_service.run_cycle(
        trigger_type="MANUAL",
        portals_override=portals,
        actor_email=user.email,
        actor_role=user.role,
    )
    return {
        "harvested_count": result.get("tenders_found", 0),
        "corrigenda_detected": result.get("corrigenda_detected", 0),
        "items": list_tender_feed(limit=30),
    }


# ── Discovery & Multi-Format Packet Upload ───────────────────────────────────

@router.post("/discover", response_model=DiscoverResponse)
async def discover(
    body: DiscoverRequest,
    user: AuthUser = Depends(get_current_user),
):
    try:
        loop = asyncio.get_event_loop()
        candidates: list[TenderCandidate] = []

        if body.mode == "simulation":
            from src.sales_agent import SalesAgent
            rfp_data = await loop.run_in_executor(None, lambda: SalesAgent().load_mock_data())

        elif body.mode == "web_scrape":
            if not body.url:
                raise HTTPException(400, "url is required for web_scrape mode")
            from src.sales_agent import SalesAgent
            rfp_data = await loop.run_in_executor(None, lambda: SalesAgent().run_real_scrape(body.url))

        elif body.mode == "pdf":
            if not body.file_id:
                raise HTTPException(400, "file_id is required for packet upload mode")
            matches = list(Path(DOWNLOADS_PATH).glob(f"{body.file_id}.*"))
            if not matches:
                raise HTTPException(404, f"Uploaded file_id '{body.file_id}' not found")
            packet_path = str(matches[0])
            from src.pdf_sales_agent import LocalPDFSalesAgent
            rfp_data = await loop.run_in_executor(
                None, lambda: LocalPDFSalesAgent(packet_path).extract_rfp_data()
            )

        elif body.mode == "inbox":
            if not body.tender_id:
                raise HTTPException(400, "tender_id is required for inbox mode")
            tender = get_tender_by_id(body.tender_id)
            if not tender:
                raise HTTPException(404, f"Tender '{body.tender_id}' not found in inbox")

            local_path = tender.get("local_file_path") or ""
            if local_path and Path(local_path).exists():
                from src.pdf_sales_agent import LocalPDFSalesAgent
                rfp_data = await loop.run_in_executor(
                    None, lambda: LocalPDFSalesAgent(local_path).extract_rfp_data()
                )
            elif tender.get("url") and str(tender["url"]).startswith("http"):
                from src.sales_agent import SalesAgent
                rfp_data = await loop.run_in_executor(
                    None, lambda: SalesAgent().run_real_scrape(tender["url"])
                )
            else:
                # Email alert tender without attached PDF — construct structured RFP payload from alert metadata
                rfp_data = {
                    "rfp_id": f"ALERT_{tender['tender_id']}",
                    "tender_ref_no": tender.get("ref_no") or tender["tender_id"],
                    "title": tender["title"],
                    "authority": tender.get("authority") or "Government Portal Alert",
                    "deadline": tender.get("deadline") or "See Alert",
                    "source_url": tender.get("url") or "Vendor Email Alert",
                    "pqr_summary": tender.get("pqr_summary") or "",
                    "corrigendum_notes": tender.get("corrigendum_note") or "",
                    "raw_text": (
                        f"Tender Title: {tender['title']}\n"
                        f"Reference: {tender.get('ref_no', '')}\n"
                        f"Authority: {tender.get('authority', '')}\n"
                        f"PQR: {tender.get('pqr_summary', '')}\n"
                        f"Corrigendum: {tender.get('corrigendum_note', '')}"
                    ),
                }

        elif body.mode == "autonomous":
            portals = body.portals or ["rites", "ireps", "ntpc", "gem"]
            from src.discovery_agent import DiscoveryAgent
            from src.portals.registry import PortalRegistry

            registry = PortalRegistry(portals=portals)
            pdf_path, portal_tenders = await loop.run_in_executor(
                None, lambda: registry.discover_and_download(preferred_tender_id=body.tender_id)
            )

            raw_candidates = list(portal_tenders)
            try:
                web_cands = await loop.run_in_executor(None, lambda: DiscoveryAgent().discover(portals))
                seen_u = {c.get("url") for c in raw_candidates}
                for wc in web_cands:
                    if wc.get("url") not in seen_u:
                        raw_candidates.append(wc)
                        seen_u.add(wc.get("url"))
            except Exception as e:
                logger.debug("Supplemental web discovery skipped: %s", e)

            raw_candidates.sort(key=lambda x: int(x.get("score") or 0), reverse=True)
            for i, c in enumerate(raw_candidates[:12]):
                candidates.append(
                    TenderCandidate(
                        tender_id=c.get("tender_id"),
                        ref_no=c.get("ref_no"),
                        title=c.get("title", "Untitled Tender"),
                        authority=c.get("authority"),
                        url=c.get("url", ""),
                        local_file_path=c.get("local_file_path"),
                        deadline=c.get("deadline"),
                        portal=c.get("portal", "web"),
                        score=int(c.get("score") or 0),
                        is_best=(i == 0),
                        description=(c.get("content") or c.get("pqr_summary") or "")[:250] or None,
                        corrigendum_note=c.get("corrigendum_note") or None,
                    )
                )

            if not pdf_path:
                pdf_path = await loop.run_in_executor(None, lambda: DiscoveryAgent().run(portals))

            if not pdf_path:
                return DiscoverResponse(
                    rfp_data={},
                    candidates=candidates,
                    error="Could not download a public NIT packet from selected portals. Pick a tender from Live Tender Inbox or upload a downloaded packet.",
                )

            from src.pdf_sales_agent import LocalPDFSalesAgent
            rfp_data = await loop.run_in_executor(
                None, lambda: LocalPDFSalesAgent(pdf_path).extract_rfp_data()
            )
        else:
            raise HTTPException(400, f"Unknown mode: {body.mode}")

        if not isinstance(rfp_data, dict):
            return DiscoverResponse(rfp_data={}, candidates=candidates, error="Invalid extraction output")
        if "error" in rfp_data:
            return DiscoverResponse(rfp_data={}, candidates=candidates, error=rfp_data["error"])

        # Compute immediate PQR Eligibility Go/No-Go Scorecard on extracted tender!
        pqr_report = PQREligibilityAgent().evaluate(rfp_data)
        return DiscoverResponse(rfp_data=rfp_data, candidates=candidates, pqr_report=pqr_report)

    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Discovery failed")
        return DiscoverResponse(rfp_data={}, error=str(e))


@router.post("/upload-rfp", response_model=UploadRfpResponse)
async def upload_rfp(
    file: UploadFile = File(...),
    user: AuthUser = Depends(get_current_user),
):
    orig_name = file.filename or "upload.pdf"
    ext = Path(orig_name).suffix.lower() or ".pdf"
    if ext not in ALLOWED_UPLOAD_EXTS:
        raise HTTPException(
            400,
            f"Unsupported file format '{ext}'. Supported: {', '.join(sorted(ALLOWED_UPLOAD_EXTS))}",
        )
    file_id = uuid.uuid4().hex
    dest = Path(DOWNLOADS_PATH) / f"{file_id}{ext}"
    contents = await file.read()
    dest.write_bytes(contents)
    record_audit_log(
        user_email=user.email,
        user_role=user.role,
        action="PACKET_UPLOADED",
        resource_type="document",
        resource_id=file_id,
        details={"filename": orig_name, "bytes": len(contents)},
    )
    return UploadRfpResponse(file_id=file_id, filename=orig_name)


# ── Job CRUD, HITL Approval, Commercial Repricing & Bid Exports ──────────────

@router.get("/jobs")
async def list_jobs_endpoint(limit: int = 15, user: AuthUser = Depends(get_current_user)):
    return {"items": list_recent_jobs(limit=limit)}


@router.post("/jobs", response_model=JobStatusResponse)
async def create_job_endpoint(
    body: CreateJobRequest,
    bg: BackgroundTasks,
    user: AuthUser = Depends(get_current_user),
):
    job = create_job(body.rfp_data, body.mode.value, body.technical_feedback, created_by=user.email)
    record_audit_log(
        user_email=user.email,
        user_role=user.role,
        action="JOB_CREATED",
        resource_type="bid_job",
        resource_id=job.job_id,
        details={"mode": body.mode.value, "title": str(body.rfp_data.get("title", ""))[:120]},
    )
    bg.add_task(start_pipeline, job)
    return _job_to_response(job)


@router.get("/jobs/{job_id}", response_model=JobStatusResponse)
async def get_job_status(job_id: str, user: AuthUser = Depends(get_current_user)):
    return _job_to_response(_get_or_404(job_id))


@router.get("/jobs/{job_id}/stream")
async def stream_job(job_id: str, user: AuthUser = Depends(get_current_user)):
    job = _get_or_404(job_id)

    async def event_generator():
        async for evt in event_bus.subscribe(job_id, ping_interval=15):
            if evt.get("__sentinel__"):
                latest = get_job(job_id)
                if latest and latest.status not in ("interrupted",):
                    break
                continue
            yield evt
            latest = get_job(job_id)
            if latest and latest.status in ("complete", "failed"):
                break

    return EventSourceResponse(event_generator())


@router.post("/jobs/{job_id}/resume", response_model=JobStatusResponse)
async def resume_job(
    job_id: str,
    body: ResumeRequest,
    user: AuthUser = Depends(require_roles("admin", "engineer")),
):
    job = _get_or_404(job_id)
    if job.status != "interrupted":
        raise HTTPException(400, f"Job is not interrupted (status={job.status})")
    record_audit_log(
        user_email=user.email,
        user_role=user.role,
        action="HITL_APPROVED",
        resource_type="bid_job",
        resource_id=job_id,
        details={
            "sku_overrides": body.sku_overrides,
            "feedback_len": len(body.technical_feedback or ""),
            "force_approve": body.force_approve,
        },
    )
    asyncio.create_task(
        resume_pipeline(
            job,
            technical_feedback=body.technical_feedback,
            sku_overrides=body.sku_overrides,
            force_approve=body.force_approve,
        )
    )
    return _job_to_response(job)


@router.post("/jobs/{job_id}/reprice")
async def reprice_job_endpoint(
    job_id: str,
    body: RepriceRequest,
    user: AuthUser = Depends(require_roles("admin", "commercial")),
):
    """Interactive Commercial Workbench repricing (RBAC: commercial or admin only)."""
    job = _get_or_404(job_id)
    if job.status != "complete":
        raise HTTPException(400, f"Job must be complete before commercial repricing (status={job.status})")

    raw_params = body.model_dump(exclude_none=True)
    # Convert nested LineCommercialOverride dicts cleanly
    if "per_line_overrides" in raw_params:
        raw_params["per_line_overrides"] = {
            k: {lk: lv for lk, lv in v.items() if lv is not None}
            for k, v in raw_params["per_line_overrides"].items()
        }
    merged_params = {**(job.commercial_params or {}), **raw_params}
    loop = asyncio.get_event_loop()
    result = await loop.run_in_executor(
        None, lambda: reprice_job_sync(job, merged_params, user.email, user.role)
    )
    return result


@router.get("/jobs/{job_id}/result", response_model=ProposalResult)
async def get_result(job_id: str, user: AuthUser = Depends(get_current_user)):
    job = _get_or_404(job_id)
    if job.status != "complete":
        raise HTTPException(400, f"Job not complete yet (status={job.status})")
    pqr = job.pqr_report or PQREligibilityAgent().evaluate(job.rfp_data)
    return ProposalResult(
        job_id=job.job_id,
        draft_response=job.draft_response,
        final_quote=job.final_quote,
        selected_sku=job.selected_sku,
        pqr_report=pqr,
        rfp_data=job.rfp_data,
    )


@router.get("/jobs/{job_id}/export/xlsx")
async def export_job_xlsx(job_id: str, user: AuthUser = Depends(get_current_user)):
    job = _get_or_404(job_id)
    if job.status != "complete":
        raise HTTPException(400, "Job must be complete before exporting bid package")
    loop = asyncio.get_event_loop()
    job_dict = {
        "job_id": job.job_id,
        "rfp_data": job.rfp_data,
        "final_quote": job.final_quote,
        "selected_sku": job.selected_sku,
        "pqr_report": job.pqr_report,
        "draft_response": job.draft_response,
    }
    path = await loop.run_in_executor(None, lambda: generate_excel_bid_package(job_dict))
    record_audit_log(user.email, user.role, "BID_EXPORTED", "bid_job", job_id, {"format": "xlsx"})
    return FileResponse(
        path=str(path),
        filename=path.name,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@router.get("/jobs/{job_id}/export/docx")
async def export_job_docx(job_id: str, user: AuthUser = Depends(get_current_user)):
    job = _get_or_404(job_id)
    if job.status != "complete":
        raise HTTPException(400, "Job must be complete before exporting Word proposal")
    loop = asyncio.get_event_loop()
    job_dict = {
        "job_id": job.job_id,
        "rfp_data": job.rfp_data,
        "final_quote": job.final_quote,
        "selected_sku": job.selected_sku,
        "pqr_report": job.pqr_report,
        "draft_response": job.draft_response,
    }
    path = await loop.run_in_executor(None, lambda: generate_word_proposal(job_dict))
    record_audit_log(user.email, user.role, "BID_EXPORTED", "bid_job", job_id, {"format": "docx"})
    return FileResponse(
        path=str(path),
        filename=path.name,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )


@router.get("/jobs/{job_id}/export/submission-zip")
async def export_submission_zip(job_id: str, user: AuthUser = Depends(get_current_user)):
    """Download complete portal-ready Submission ZIP (.xlsx + .docx + PQR PDF + Vault Certificates)."""
    job = _get_or_404(job_id)
    if job.status != "complete":
        raise HTTPException(400, "Job must be complete before exporting submission ZIP")
    pqr = job.pqr_report or PQREligibilityAgent().evaluate(job.rfp_data)
    loop = asyncio.get_event_loop()
    job_dict = {
        "job_id": job.job_id,
        "rfp_data": job.rfp_data,
        "final_quote": job.final_quote,
        "selected_sku": job.selected_sku,
        "pqr_report": pqr,
        "draft_response": job.draft_response,
    }
    path = await loop.run_in_executor(None, lambda: generate_submission_zip(job_dict))
    record_audit_log(
        user.email,
        user.role,
        "BID_EXPORTED",
        "bid_job",
        job_id,
        {"format": "submission_zip", "certificates_bundled": len(pqr.get("matched_certificates") or [])},
    )
    return FileResponse(
        path=str(path),
        filename=path.name,
        media_type="application/zip",
    )


@router.delete("/jobs/{job_id}")
async def cancel_job(
    job_id: str,
    user: AuthUser = Depends(require_roles("admin", "sales", "engineer")),
):
    job = _get_or_404(job_id)
    if job.task and not job.task.done():
        job.task.cancel()
    job.status = "failed"
    job.error  = f"Cancelled by {user.email}"
    job.persist()
    record_audit_log(user.email, user.role, "JOB_CANCELLED", "bid_job", job_id)
    return {"cancelled": True}


def _get_or_404(job_id: str):
    job = get_job(job_id)
    if not job:
        raise HTTPException(404, f"Job '{job_id}' not found")
    return job


def _job_to_response(job) -> JobStatusResponse:
    return JobStatusResponse(
        job_id=job.job_id,
        status=JobStatus(job.status),
        progress_pct=job.progress_pct,
        current_node=job.current_node,
        selected_sku=job.selected_sku or None,
        final_quote=job.final_quote or None,
        pqr_report=job.pqr_report or None,
        draft_response=job.draft_response or None,
        error=job.error,
        created_at=job.created_at,
        completed_at=job.completed_at,
    )
