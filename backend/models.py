from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class AcquisitionMode(str, Enum):
    simulation  = "simulation"
    web_scrape  = "web_scrape"
    pdf         = "pdf"
    autonomous  = "autonomous"
    inbox       = "inbox"


class JobStatus(str, Enum):
    pending     = "pending"
    running     = "running"
    interrupted = "interrupted"
    complete    = "complete"
    failed      = "failed"


# ── Requests ──────────────────────────────────────────────────────────────────

class DiscoverRequest(BaseModel):
    mode: AcquisitionMode
    url: Optional[str]           = None
    file_id: Optional[str]       = None
    portals: Optional[List[str]] = None
    tender_id: Optional[str]     = None


class CreateJobRequest(BaseModel):
    rfp_data: dict
    mode: AcquisitionMode
    technical_feedback: str = ""


class ResumeRequest(BaseModel):
    technical_feedback: str = ""
    sku_overrides: Dict[str, str] = Field(default_factory=dict)
    force_approve: bool = True


class LineCommercialOverride(BaseModel):
    margin_pct: Optional[float] = None
    discount_pct: Optional[float] = None
    quantity: Optional[int] = None
    unit_price: Optional[float] = None


class RepriceRequest(BaseModel):
    default_margin_pct: Optional[float] = None
    copper_inr_per_kg: Optional[float] = None
    aluminium_inr_per_kg: Optional[float] = None
    freight_distance_km: Optional[float] = None
    freight_rate_per_drum_km: Optional[float] = None
    transit_insurance_pct: Optional[float] = None
    payment_credit_days: Optional[int] = None
    annual_interest_rate_pct: Optional[float] = None
    emd_amount_inr: Optional[float] = None
    pbg_pct: Optional[float] = None
    per_line_overrides: Dict[str, LineCommercialOverride] = Field(default_factory=dict)


# ── Nested response models ────────────────────────────────────────────────────

class ComplianceRow(BaseModel):
    parameter: str
    required:  str
    offered:   str
    status:    str
    evidence:  Optional[str] = None


class AlternativeSku(BaseModel):
    sku_id:      str
    description: str
    unit_price:  float
    confidence:  int


class SkuMatch(BaseModel):
    line_no:             Optional[str] = None
    rfp_item_name:       str
    selected_sku:        str
    matched_description: Optional[str] = None
    quantity:            Optional[int] = None
    confidence:          int
    disposition:         Optional[str] = None
    citation:            Optional[str] = None
    reason:              str
    unverified_clauses:  List[str] = Field(default_factory=list)
    critic_verdict:      Optional[str] = None
    critic_finding:      Optional[str] = None
    compliance_matrix:   List[ComplianceRow] = Field(default_factory=list)
    alternatives:        List[AlternativeSku] = Field(default_factory=list)


class LineItem(BaseModel):
    line_no:           Optional[str] = None
    rfp_item_name:     Optional[str] = None
    sku_id:            Optional[str] = None
    description:       str
    hsn_code:          Optional[str] = "8544"
    unit_price:        float
    margin_pct:        Optional[float] = 22.0
    discount_pct:      Optional[float] = 0.0
    quoted_unit_price: Optional[float] = None
    quantity:          int
    drums:             Optional[int] = 0
    subtotal:          float
    quoted_subtotal:   Optional[float] = None
    is_rate_contract:  bool = False


class Quote(BaseModel):
    line_items:               List[LineItem]
    material_subtotal:        Optional[float] = 0.0
    material_quoted_subtotal: Optional[float] = 0.0
    service_fees:             float
    matched_services:         List[Dict[str, Any]] = Field(default_factory=list)
    total_drums:              Optional[int] = 0
    base_total:               float
    freight_cost:             Optional[float] = 0.0
    finance_cost:             Optional[float] = 0.0
    finance_breakdown:        Optional[Dict[str, float]] = None
    margin_pct:               Optional[float] = 22.0
    margin_amount:            float
    final_total_price:        float
    gst_rate_pct:             Optional[float] = 18.0
    gst_amount:               Optional[float] = 0.0
    grand_total_incl_gst:     Optional[float] = 0.0
    metal_index_basis:        Optional[Dict[str, float]] = None
    commercial_params:        Optional[Dict[str, Any]] = None


# ── Responses ─────────────────────────────────────────────────────────────────

class UploadRfpResponse(BaseModel):
    file_id:  str
    filename: str


class TenderCandidate(BaseModel):
    tender_id:        Optional[str] = None
    ref_no:           Optional[str] = None
    title:            str
    authority:        Optional[str] = None
    url:              str
    local_file_path:  Optional[str] = None
    deadline:         Optional[str] = None
    portal:           Optional[str] = None
    score:            int = 0
    is_best:          bool = False
    description:      Optional[str] = None
    corrigendum_note: Optional[str] = None


class DiscoverResponse(BaseModel):
    rfp_data:   dict
    candidates: List[TenderCandidate] = Field(default_factory=list)
    pqr_report: Optional[dict] = None
    error:      Optional[str] = None


class JobStatusResponse(BaseModel):
    job_id:         str
    status:         JobStatus
    progress_pct:   int = 0
    current_node:   Optional[str] = None
    selected_sku:   Optional[List[dict]] = None
    final_quote:    Optional[dict]       = None
    pqr_report:     Optional[dict]       = None
    draft_response: Optional[str]        = None
    error:          Optional[str]        = None
    created_at:     datetime
    completed_at:   Optional[datetime]   = None


class ProposalResult(BaseModel):
    job_id:         str
    draft_response: str
    final_quote:    dict
    selected_sku:   List[dict]
    pqr_report:     dict = Field(default_factory=dict)
    rfp_data:       dict
