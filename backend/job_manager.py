# backend/job_manager.py — Durable Multi-Worker Checkpointed Job Orchestrator
import asyncio
import logging
import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, Optional

from src.config import CONFIDENCE_THRESHOLD
from src.db import load_job_record, record_audit_log, save_job_record
from src.event_bus import event_bus
from src.master_agent import NODE_PROGRESS, app as agent_workflow
from src.pricing_agent import PricingAgent
from src.synthesis_agent import SynthesisAgent

logger = logging.getLogger(__name__)

_executor = ThreadPoolExecutor(max_workers=4)
_jobs: dict[str, "JobRecord"] = {}
USE_EXTERNAL_WORKER = os.environ.get("USE_EXTERNAL_WORKER", "false").lower() in ("1", "true", "yes")


@dataclass
class JobRecord:
    job_id:             str
    status:             str
    rfp_data:           dict
    mode:               str            = "simulation"
    created_by:         str            = "system"
    technical_feedback: str            = ""
    sku_overrides:      Dict[str, str] = field(default_factory=dict)
    commercial_params:  Dict[str, Any] = field(default_factory=dict)
    force_approve:      bool           = False
    current_node:       Optional[str]  = None
    progress_pct:       int            = 0
    selected_sku:       list           = field(default_factory=list)
    final_quote:        dict           = field(default_factory=dict)
    pqr_report:         dict           = field(default_factory=dict)
    draft_response:     str            = ""
    error:              Optional[str]  = None
    needs_human_review: bool           = False
    task:               Optional[object] = None
    created_at:         datetime       = field(default_factory=datetime.utcnow)
    completed_at:       Optional[datetime] = None

    def persist(self) -> None:
        try:
            save_job_record({
                "job_id": self.job_id,
                "status": self.status,
                "mode": self.mode,
                "current_node": self.current_node,
                "progress_pct": self.progress_pct,
                "rfp_data": self.rfp_data,
                "selected_sku": self.selected_sku,
                "final_quote": self.final_quote,
                "pqr_report": self.pqr_report,
                "commercial_params": self.commercial_params,
                "draft_response": self.draft_response,
                "technical_feedback": self.technical_feedback,
                "sku_overrides": self.sku_overrides,
                "needs_human_review": self.needs_human_review,
                "created_by": self.created_by,
                "error": self.error,
                "created_at": self.created_at.isoformat(),
                "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            })
        except Exception as e:
            logger.warning("Could not persist job %s: %s", self.job_id, e)


def create_job(
    rfp_data: dict,
    mode: str,
    feedback: str = "",
    created_by: str = "system",
) -> JobRecord:
    job = JobRecord(
        job_id=str(uuid.uuid4()),
        status="pending",
        mode=mode,
        rfp_data=rfp_data,
        technical_feedback=feedback,
        created_by=created_by,
    )
    _jobs[job.job_id] = job
    job.persist()
    return job


def get_job(job_id: str) -> Optional[JobRecord]:
    # In multi-worker / external-worker mode, always prefer fresh DB state if present
    saved = load_job_record(job_id)
    if saved:
        job = _jobs.get(job_id)
        if not job or event_bus.is_redis:
            job = JobRecord(
                job_id=saved["job_id"],
                status=saved["status"],
                mode=saved.get("mode", "simulation"),
                created_by=saved.get("created_by", "system"),
                rfp_data=saved["rfp_data"],
                technical_feedback=saved.get("technical_feedback", ""),
                sku_overrides=saved.get("sku_overrides") or {},
                commercial_params=saved.get("commercial_params") or {},
                current_node=saved.get("current_node"),
                progress_pct=saved.get("progress_pct", 0),
                selected_sku=saved.get("selected_sku") or [],
                final_quote=saved.get("final_quote") or {},
                pqr_report=saved.get("pqr_report") or {},
                draft_response=saved.get("draft_response") or "",
                needs_human_review=saved.get("needs_human_review", False),
                error=saved.get("error"),
                created_at=datetime.fromisoformat(saved["created_at"]),
                completed_at=datetime.fromisoformat(saved["completed_at"]) if saved.get("completed_at") else None,
            )
            _jobs[job_id] = job
        return job
    return _jobs.get(job_id)


async def start_pipeline(job: JobRecord):
    job.status = "running"
    job.persist()
    if USE_EXTERNAL_WORKER and event_bus.is_redis:
        event_bus.enqueue_task({"action": "start", "job_id": job.job_id})
        return
    loop = asyncio.get_event_loop()
    job.task = loop.run_in_executor(_executor, _run_graph_sync, job)
    await job.task


def _put_event(job: JobRecord, event_type: str, data: dict):
    event_bus.publish_sync(job.job_id, event_type, data)


def _base_inputs(job: JobRecord) -> dict:
    return {
        "rfp_data":           job.rfp_data,
        "technical_feedback": job.technical_feedback,
        "sku_overrides":      job.sku_overrides,
        "commercial_params":  job.commercial_params,
        "force_approve":      job.force_approve,
        "skip_discovery":     True,
        "skip_decomposition": False,
        "portal_names":       [],
        "pdf_path":           "",
        "technical_reqs":     "",
        "testing_reqs":       "",
        "commercial_reqs":    "",
        "pqr_report":         {},
        "selected_sku":       [],
        "needs_human_review": False,
        "final_quote":        {},
        "draft_response":     "",
        "human_review_notes": "",
    }


def _process_node(job: JobRecord, node_name: str, state_delta: dict):
    if node_name == "__interrupt__":
        return
    if not isinstance(state_delta, dict):
        state_delta = {}

    progress = NODE_PROGRESS.get(node_name, job.progress_pct)
    job.current_node = node_name
    job.progress_pct = progress

    _put_event(job, "node_start", {
        "node":    node_name,
        "message": f"Agent '{node_name}' running...",
    })

    payload: dict = {}
    if node_name == "decompose":
        job.rfp_data["_technical_reqs"]  = state_delta.get("technical_reqs", "")
        job.rfp_data["_testing_reqs"]    = state_delta.get("testing_reqs", "")
        job.rfp_data["_commercial_reqs"] = state_delta.get("commercial_reqs", "")
        if state_delta.get("pqr_report"):
            job.pqr_report = state_delta["pqr_report"]
            payload = {"pqr_report": job.pqr_report}
    elif node_name == "technical":
        skus = state_delta.get("selected_sku", [])
        job.selected_sku       = skus
        job.needs_human_review = state_delta.get("needs_human_review", False)
        payload = {"selected_sku": skus}
    elif node_name == "pricing":
        quote = state_delta.get("final_quote", {})
        job.final_quote = quote
        payload = {"final_quote": quote}
    elif node_name == "synthesis":
        job.draft_response = state_delta.get("draft_response", "")

    job.persist()
    _put_event(job, "node_complete", {
        "node":         node_name,
        "progress_pct": progress,
        "payload":      payload,
    })


def _thread_config(job: JobRecord) -> dict:
    return {"configurable": {"thread_id": job.job_id}}


def _check_checkpoint_interrupt(job: JobRecord, config: dict) -> bool:
    state_snap = agent_workflow.get_state(config)
    if state_snap and state_snap.next and "human_review" in state_snap.next:
        low_conf = [
            s for s in job.selected_sku
            if (s.get("confidence") or 0) < CONFIDENCE_THRESHOLD
            and s.get("disposition") not in ("NO_BID", "ENGINEER_APPROVED")
        ]
        if not low_conf:
            low_conf = job.selected_sku
        job.status = "interrupted"
        job.persist()
        _put_event(job, "interrupted", {
            "message": "Engineering review required for specification deviations or low-confidence items",
            "low_confidence_items": low_conf,
        })
        return True
    return False


def _run_graph_sync(job: JobRecord):
    config = _thread_config(job)
    try:
        inputs = _base_inputs(job)
        for output in agent_workflow.stream(inputs, config=config):
            for node_name, state_delta in output.items():
                _process_node(job, node_name, state_delta)

        if _check_checkpoint_interrupt(job, config):
            return

        job.status       = "complete"
        job.completed_at = datetime.utcnow()
        job.persist()
        _put_event(job, "complete", {
            "job_id":         job.job_id,
            "draft_response": job.draft_response,
        })
    except Exception as e:
        logger.exception("Pipeline failed for job %s", job.job_id)
        job.status = "failed"
        job.error  = str(e)
        job.persist()
        _put_event(job, "error", {"message": str(e), "node": job.current_node})
    finally:
        event_bus.publish_sync(job.job_id, None)


async def resume_pipeline(
    job: JobRecord,
    technical_feedback: str = "",
    sku_overrides: Optional[Dict[str, str]] = None,
    force_approve: bool = True,
):
    job.technical_feedback = technical_feedback
    if sku_overrides:
        job.sku_overrides.update(sku_overrides)
    job.force_approve      = force_approve
    job.status             = "running"
    job.needs_human_review = False
    job.progress_pct       = 55
    job.persist()

    if USE_EXTERNAL_WORKER and event_bus.is_redis:
        event_bus.enqueue_task({"action": "resume", "job_id": job.job_id})
        return

    loop = asyncio.get_event_loop()
    job.task = loop.run_in_executor(_executor, _run_resume_sync, job)
    await job.task


def _run_resume_sync(job: JobRecord):
    config = _thread_config(job)
    try:
        snap = agent_workflow.get_state(config)
        has_checkpoint = bool(snap and snap.values)

        if has_checkpoint:
            agent_workflow.update_state(
                config,
                {
                    "technical_feedback": job.technical_feedback,
                    "sku_overrides": job.sku_overrides,
                    "commercial_params": job.commercial_params,
                    "force_approve": job.force_approve,
                },
                as_node="decompose",
            )
            stream_iter = agent_workflow.stream(None, config=config)
        else:
            inputs = {
                **_base_inputs(job),
                "technical_reqs": job.rfp_data.get("_technical_reqs", "") or job.rfp_data.get("raw_text", ""),
                "testing_reqs": job.rfp_data.get("_testing_reqs", "") or job.rfp_data.get("raw_text", ""),
                "commercial_reqs": job.rfp_data.get("_commercial_reqs", ""),
                "pqr_report": job.pqr_report,
                "skip_decomposition": True,
            }
            stream_iter = agent_workflow.stream(inputs, config=config)

        for output in stream_iter:
            for node_name, state_delta in output.items():
                if node_name in ("discovery", "extraction", "decompose"):
                    continue
                _process_node(job, node_name, state_delta)

        if _check_checkpoint_interrupt(job, config):
            return

        job.status       = "complete"
        job.completed_at = datetime.utcnow()
        job.persist()
        _put_event(job, "complete", {
            "job_id":         job.job_id,
            "draft_response": job.draft_response,
        })
    except Exception as e:
        logger.exception("Resume pipeline failed for job %s", job.job_id)
        job.status = "failed"
        job.error  = str(e)
        job.persist()
        _put_event(job, "error", {"message": str(e), "node": job.current_node})
    finally:
        event_bus.publish_sync(job.job_id, None)


def reprice_job_sync(
    job: JobRecord,
    commercial_params: dict[str, Any],
    actor_email: str,
    actor_role: str,
) -> dict[str, Any]:
    """
    Deterministic Commercial Repricing (Option 6):
    Recalculates BOM, per-line margins/discounts, LME Copper/Al rates, FOR freight,
    working capital credit days, EMD/PBG finance charges, and GST instantaneously,
    updates the proposal pricing schedule, persists to DB, and writes an Audit Log entry.
    """
    valid_items = [
        item for item in (job.selected_sku or [])
        if (item.get("selected_sku") or "").strip() and item.get("disposition") != "NO_BID"
    ]
    testing_reqs = job.rfp_data.get("_testing_reqs", "") or job.rfp_data.get("testing_summary", "")

    new_quote = PricingAgent().calculate_quote(
        valid_items,
        testing_reqs=testing_reqs,
        commercial_params=commercial_params,
    )
    job.commercial_params = new_quote.get("commercial_params", commercial_params)
    job.final_quote = new_quote

    # Append/refresh commercial addendum note cleanly without slow LLM wait
    updated_table = SynthesisAgent._format_pricing_table(new_quote)
    marker = "\n\n---\n### REVISED COMMERCIAL SCHEDULE (LOCKED BY COMMERCIAL DESK)\n"
    base_draft = job.draft_response.split(marker)[0] if job.draft_response else ""
    job.draft_response = (
        f"{base_draft}{marker}"
        f"*Updated by {actor_email} ({actor_role}) • Blended Margin: {new_quote['margin_pct']}% • "
        f"Freight: ₹{new_quote['freight_cost']:,.2f} • Finance/EMD/PBG: ₹{new_quote['finance_cost']:,.2f}*\n\n"
        f"{updated_table}"
    )
    job.persist()

    record_audit_log(
        user_email=actor_email,
        user_role=actor_role,
        action="COMMERCIAL_REPRICED",
        resource_type="bid_job",
        resource_id=job.job_id,
        details={
            "blended_margin_pct": new_quote.get("margin_pct"),
            "freight_cost": new_quote.get("freight_cost"),
            "finance_cost": new_quote.get("finance_cost"),
            "grand_total_incl_gst": new_quote.get("grand_total_incl_gst"),
            "copper_inr_per_kg": new_quote.get("metal_index_basis", {}).get("copper_inr_per_kg"),
            "aluminium_inr_per_kg": new_quote.get("metal_index_basis", {}).get("aluminium_inr_per_kg"),
        },
    )
    return {
        "final_quote": job.final_quote,
        "draft_response": job.draft_response,
    }
