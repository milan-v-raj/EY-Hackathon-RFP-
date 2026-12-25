# tests/test_platform.py — End-to-End Verification Suite for Autonomous RFP Platform v2.0
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import openpyxl
from fastapi.testclient import TestClient

from backend.main import app
from src.db import list_all_skus, list_tender_feed
from src.document_parser import TenderDocumentParser
from src.export_service import generate_excel_bid_package, generate_word_proposal
from src.pricing_agent import PricingAgent
from src.spec_engine import (
    parse_cable_requirement,
    rank_candidates_for_item,
    score_sku_against_spec,
)


def run_verification() -> None:
    # 1. Parametric PIM Database
    skus = list_all_skus()
    assert len(skus) >= 65, f"Expected >=65 parametric SKUs, got {len(skus)}"
    print(f"[1/6] Parametric PIM Catalog OK: {len(skus)} SKUs loaded")

    # 2. Layout-Aware PDF Table Parser
    parser = TenderDocumentParser()
    rites_pdf = ROOT / "data" / "pdfs" / "RITES_66KV_XLPE_Cable_NIT.pdf"
    pdf_res = parser.parse(str(rites_pdf))
    assert "error" not in pdf_res and pdf_res["page_count"] >= 1
    print(f"[2/6] PDF Layout & Table Grid Parser OK: {rites_pdf.name} ({pdf_res['page_count']} pages)")

    # 3. Native Excel BOQ + Multi-File ZIP Bundle Parser
    tmp_xlsx = ROOT / "data" / "downloads" / "_verify_boq.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "BOQ1"
    ws.append(["Tender Inviting Authority: NTPC Limited"])
    ws.append(["Sl. No", "Item Description", "Quantity", "Units"])
    ws.append(["1.01", "Supply of 33kV 3C x 400 sq.mm Aluminium XLPE Armoured Cable A2XWY", 4.5, "km"])
    ws.append(["1.02", "Supply of 1.1kV 12 Core 1.5 sq.mm Copper XLPE Armoured Control Cable 2XWY", 2500, "Meters"])
    wb.save(tmp_xlsx)

    xlsx_res = parser.parse(str(tmp_xlsx))
    assert len(xlsx_res["boq_items"]) == 2
    assert xlsx_res["boq_items"][0]["quantity"] == 4500  # 4.5 km -> 4,500 m
    assert xlsx_res["boq_items"][1]["quantity"] == 2500

    tmp_zip = ROOT / "data" / "downloads" / "_verify_bundle.zip"
    with zipfile.ZipFile(tmp_zip, "w") as zf:
        zf.write(tmp_xlsx, arcname="BOQ_Schedule.xlsx")
    zip_res = parser.parse(str(tmp_zip))
    assert len(zip_res["boq_items"]) == 2
    tmp_xlsx.unlink(missing_ok=True)
    tmp_zip.unlink(missing_ok=True)
    print("[3/6] Excel BOQ & ZIP Bundle Parser OK (4.5 km -> 4,500 m deterministic extraction)")

    # 4. Parametric Spec Engine & Undersized Conductor Hard-Constraint Guardrail
    _, cands_33 = rank_candidates_for_item("33kV 3C x 400 sq.mm A2XWY XLPE Armoured Cable", skus)
    assert cands_33[0]["sku_id"] == "HV_33KV_3C_400" and cands_33[0]["confidence"] >= 90

    req_66 = parse_cable_requirement("66kV, 1 Core, 1000 sqmm Copper XLPE Armoured Cable")
    sku_400 = next(s for s in skus if s["sku_id"] == "EHV_66KV_1C_400")
    bad_eval = score_sku_against_spec(req_66, sku_400)
    assert bad_eval["confidence"] <= 55 and len(bad_eval["hard_violations"]) >= 1

    _, cands_66 = rank_candidates_for_item("66kV, 1 Core, 1000 sqmm Copper XLPE Armoured Cable", skus)
    assert cands_66[0]["sku_id"] == "EHV_66KV_1C_1000_CU" and cands_66[0]["confidence"] >= 90
    print(
        f"[4/6] Parametric Spec Engine OK: 66kV 1000 sq.mm Cu -> {cands_66[0]['sku_id']} "
        f"({cands_66[0]['confidence']}%), undersized 400 sq.mm blocked at {bad_eval['confidence']}%"
    )

    # 5. Deterministic Multi-Item Commercial Pricing (No dropped items, no merged feeders)
    pricing = PricingAgent()
    quote = pricing.calculate_quote(
        [
            {"line_no": "1", "rfp_item_name": "Feeder A: 11kV 3C 185", "selected_sku": "HV_11KV_3C_185", "quantity": 2000},
            {"line_no": "2", "rfp_item_name": "Feeder B: 11kV 3C 185", "selected_sku": "HV_11KV_3C_185", "quantity": 3000},
            {"line_no": "3", "rfp_item_name": "Control 12C 1.5", "selected_sku": "CTRL_12C_1.5_CU", "quantity": 1000},
        ],
        testing_reqs="High Voltage Spark Test, Conductor Resistance Test, Flammability IS:10810",
    )
    assert len(quote["line_items"]) == 3, f"Expected 3 line items, got {len(quote['line_items'])}"
    assert quote["grand_total_incl_gst"] > quote["final_total_price"] > quote["base_total"]
    print(
        f"[5/6] Deterministic Multi-Item Costing OK: {len(quote['line_items'])} rows, "
        f"{quote['total_drums']} drums, Landed Quote = INR {quote['grand_total_incl_gst']:,.2f}"
    )

    # 6. Enterprise XLSX/DOCX Exporters & FastAPI REST Endpoints
    dummy_job = {
        "job_id": "verify12345678",
        "rfp_data": {"title": "Verification NIT", "authority": "NTPC", "deadline": "2026-12-31"},
        "final_quote": quote,
        "selected_sku": [
            {
                "line_no": "1",
                "rfp_item_name": "33kV 3C 400",
                "selected_sku": "HV_33KV_3C_400",
                "compliance_matrix": cands_33[0]["compliance_matrix"],
            }
        ],
        "draft_response": "# Test Proposal\n\n## 1. Executive Summary\nAll compliant.",
    }
    xlsx_p = generate_excel_bid_package(dummy_job)
    docx_p = generate_word_proposal(dummy_job)
    assert xlsx_p.exists() and docx_p.exists()
    xlsx_p.unlink(missing_ok=True)
    docx_p.unlink(missing_ok=True)

    client = TestClient(app)
    assert client.get("/api/health").status_code == 200
    tok = client.post("/api/auth/login", json={"email": "admin@bidops.local", "password": "admin123"}).json()["access_token"]
    auth_h = {"Authorization": f"Bearer {tok}"}
    assert len(client.get("/api/catalog", headers=auth_h).json()["items"]) >= 65
    assert len(list_tender_feed()) >= 1
    assert client.get("/api/tenders", headers=auth_h).status_code == 200
    print("[6/6] XLSX/DOCX Bid Exporters & FastAPI Endpoints OK! All verification checks PASSED.")


if __name__ == "__main__":
    run_verification()
