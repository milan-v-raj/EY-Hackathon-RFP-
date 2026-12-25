# backend/routers/company.py — Company Profile, Certificate Vault & PQR Evaluation API
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel

from src.auth import AuthUser, get_current_user, require_roles
from src.config import CERTIFICATES_PATH
from src.db import (
    delete_certificate,
    get_company_profile,
    list_certificates,
    record_audit_log,
    update_company_profile,
    upsert_certificate,
)
from src.pqr_agent import PQREligibilityAgent

router = APIRouter()


class CompanyProfileUpdate(BaseModel):
    company_name: Optional[str] = None
    max_voltage_kv: Optional[float] = None
    annual_turnover_cr: Optional[float] = None
    years_experience: Optional[int] = None
    past_supply_km: Optional[float] = None
    rdso_approved: Optional[bool] = None
    iso_certified: Optional[bool] = None
    plant_location: Optional[str] = None
    default_margin_pct: Optional[float] = None


class CertificateCreateRequest(BaseModel):
    cert_id: Optional[str] = None
    cert_type: str = "BIS_LICENSE"
    standard_code: str
    title: str
    issuing_body: str
    certificate_no: str
    valid_from: Optional[str] = None
    valid_until: str
    max_voltage_kv: float = 1.1
    status: str = "ACTIVE"


class EvaluatePqrRequest(BaseModel):
    rfp_data: dict


@router.get("/company/profile")
async def get_profile(user: AuthUser = Depends(get_current_user)):
    return {"profile": get_company_profile(), "viewer": user.role}


@router.put("/company/profile")
async def put_profile(
    body: CompanyProfileUpdate,
    user: AuthUser = Depends(require_roles("admin", "engineer", "commercial")),
):
    updates = {k: v for k, v in body.model_dump().items() if v is not None}
    updated = update_company_profile(updates)
    record_audit_log(
        user_email=user.email,
        user_role=user.role,
        action="COMPANY_PROFILE_UPDATED",
        resource_type="company_profile",
        resource_id="1",
        details=updates,
    )
    return {"profile": updated}


@router.get("/company/certificates")
async def get_certificates(user: AuthUser = Depends(get_current_user)):
    return {"items": list_certificates()}


@router.post("/company/certificates")
async def create_or_update_certificate(
    body: CertificateCreateRequest,
    user: AuthUser = Depends(require_roles("admin", "engineer")),
):
    saved = upsert_certificate(body.model_dump())
    record_audit_log(
        user_email=user.email,
        user_role=user.role,
        action="CERTIFICATE_SAVED",
        resource_type="certificate",
        resource_id=saved.get("cert_id", ""),
        details={"standard_code": body.standard_code, "certificate_no": body.certificate_no},
    )
    return {"certificate": saved}


@router.post("/company/certificates/{cert_id}/upload")
async def upload_certificate_pdf(
    cert_id: str,
    file: UploadFile = File(...),
    user: AuthUser = Depends(require_roles("admin", "engineer")),
):
    existing = next((c for c in list_certificates() if c["cert_id"] == cert_id), None)
    if not existing:
        raise HTTPException(404, f"Certificate '{cert_id}' not found")
    ext = Path(file.filename or "cert.pdf").suffix.lower() or ".pdf"
    if ext != ".pdf":
        raise HTTPException(400, "Only PDF certificate files are accepted")
    dest = Path(CERTIFICATES_PATH) / f"{cert_id}.pdf"
    dest.write_bytes(await file.read())
    existing["file_path"] = str(dest)
    saved = upsert_certificate(existing)
    record_audit_log(
        user_email=user.email,
        user_role=user.role,
        action="CERTIFICATE_PDF_UPLOADED",
        resource_type="certificate",
        resource_id=cert_id,
        details={"filename": file.filename},
    )
    return {"certificate": saved}


@router.delete("/company/certificates/{cert_id}")
async def remove_certificate(
    cert_id: str,
    user: AuthUser = Depends(require_roles("admin", "engineer")),
):
    ok = delete_certificate(cert_id)
    if not ok:
        raise HTTPException(404, f"Certificate '{cert_id}' not found")
    record_audit_log(
        user_email=user.email,
        user_role=user.role,
        action="CERTIFICATE_DELETED",
        resource_type="certificate",
        resource_id=cert_id,
    )
    return {"deleted": True, "cert_id": cert_id}


@router.post("/company/evaluate-pqr")
async def evaluate_pqr_endpoint(
    body: EvaluatePqrRequest,
    user: AuthUser = Depends(get_current_user),
):
    report = PQREligibilityAgent().evaluate(body.rfp_data)
    return {"pqr_report": report}
