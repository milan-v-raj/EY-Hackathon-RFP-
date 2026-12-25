# tests/test_bidding_tools.py — End-to-End Tests for Enterprise v3.5 Bid-Desk Tools
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import openpyxl
from fastapi.testclient import TestClient

from backend.job_manager import create_job
from backend.main import app
from setup_sql import ensure_db_initialized
from src.bidding_tools import (
    estimate_mto_cable_cost,
    fill_boq_excel_template,
    generate_prebid_queries,
    simulate_reverse_auction,
)


def _login(client: TestClient, email: str, password: str) -> dict[str, str]:
    r = client.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_v35_bidding_tools() -> None:
    ensure_db_initialized()

    # ── 1. Pre-Bid Query Generator ───────────────────────────────────────────
    rfp_mock = {
        "title": "33kV TR-XLPE Power Cable Supply Tender",
        "authority": "BSES Rajdhani Power Ltd",
        "tender_ref_no": "CMC/BR/26/TRXLPE",
        "deadline": "2027-02-15",
        "boq_verification": {
            "sequence_status": "GAP_DETECTED",
            "missing_line_numbers": [2],
            "checksum_status": "CHECKSUM_MISMATCH",
            "stated_total_m": 10000,
            "extracted_total_m": 7500,
            "unreadable_scanned_pages": 1,
        },
    }
    sku_mock = [
        {
            "line_no": "1",
            "rfp_item_name": "33kV 3C x 240 sq.mm Aluminium TR-XLPE Water-Blocked Cable",
            "selected_sku": "HV_33KV_3C_240",
            "quantity": 7500,
            "confidence": 68,
            "citation": "NIT Page 4",
            "critic_verdict": "FLAGGED_RISK",
            "critic_finding": "Longitudinal water-blocking test per IEC 60502-2 Annex D not attested in catalog.",
            "compliance_matrix": [
                {
                    "parameter": "Water-Tree Retardant Insulation (TR-XLPE)",
                    "required": "TR-XLPE",
                    "offered": "Not explicitly stated in SKU datasheet",
                    "status": "UNVERIFIED_IN_DATASHEET",
                },
            ],
        }
    ]
    pqr_mock = {
        "checks": [
            {"criterion": "Max Voltage Capability", "required": "66 kV", "company_status": "33 kV", "status": "FAIL"},
        ]
    }
    queries = generate_prebid_queries(rfp_mock, sku_mock, pqr_mock)
    assert len(queries) >= 5, f"Expected >=5 Pre-Bid queries, got {len(queries)}"
    cats = {q["category"] for q in queries}
    assert {"BOQ_COMPLETENESS", "TECHNICAL_GTP", "COMMERCIAL_PQR"} <= cats
    print(f"[1/4] Pre-Bid Query Generator OK ({len(queries)} formal queries drafted across {sorted(cats)})")

    # ── 2. Make-to-Order (MTO) Parametric Cable BOM & Cost Estimator ─────────
    mto_al = estimate_mto_cable_cost(
        "33kV 3C x 240 sq.mm Aluminium TR-XLPE Cable with Longitudinal Water-Blocking Tape and Anti-Termite Sheath",
        copper_inr_per_kg=880.0,
        aluminium_inr_per_kg=240.0,
        length_m=3000,
        margin_pct=18.0,
    )
    assert mto_al["parsed_design"]["voltage_kv"] == 33.0
    assert mto_al["parsed_design"]["insulation"] == "TR-XLPE"
    assert mto_al["bom_weights_kg_per_km"]["conductor_metal"] > 1900
    assert mto_al["cost_breakdown_inr_per_m"]["special_features_adder"] > 0
    assert mto_al["cost_breakdown_inr_per_m"]["quoted_unit_price"] > mto_al["cost_breakdown_inr_per_m"]["ex_works_unit_cost"]

    # Physics check: Single-core 11kV AC cable must auto-switch to non-magnetic Aluminium armour (AWA)
    mto_1c = estimate_mto_cable_cost("11kV 1C x 400 sq.mm Copper XLPE Armoured AC Power Cable")
    assert mto_1c["parsed_design"]["armour_type"] == "AWA", mto_1c["parsed_design"]
    print(
        f"[2/4] MTO Parametric Cable BOM Coster OK (33kV 3Cx240 TR-XLPE = INR {mto_al['cost_breakdown_inr_per_m']['quoted_unit_price']}/m, "
        f"{mto_al['bom_weights_kg_per_km']['total_cable_weight_kg_km']} kg/km)"
    )

    # ── 3. Reverse Auction (RA) Floor-Price & Live L1 Simulator ──────────────
    sample_quote = {
        "base_total": 10000000.0,
        "freight_cost": 150000.0,
        "finance_cost": 250000.0,
        "final_total_price": 12480000.0,
        "gst_rate_pct": 18.0,
        "grand_total_incl_gst": 14726400.0,
        "line_items": [
            {
                "line_no": "1",
                "rfp_item_name": "Supply of 11kV 3C x 185 sq.mm Aluminium XLPE Armoured Cable",
                "sku_id": "HV_11KV_3C_185",
                "description": "11kV 3 Core 185 sq.mm Aluminium XLPE SWA Cable",
                "unit_price": 2100.0,
                "quoted_unit_price": 2520.0,
                "quantity": 2000,
            },
            {
                "line_no": "2",
                "rfp_item_name": "Supply of 33kV 3C x 400 sq.mm Aluminium XLPE Armoured Cable",
                "sku_id": "HV_33KV_3C_400",
                "description": "33kV 3 Core 400 sq.mm Aluminium XLPE SWA Cable",
                "unit_price": 4800.0,
                "quoted_unit_price": 5760.0,
                "quantity": 1000,
            },
        ],
    }
    ra_safe = simulate_reverse_auction(sample_quote, min_margin_pct=4.0, competitor_l1_incl_gst=14200000.0, decrement_pct=0.5)
    assert ra_safe["l1_analysis"]["verdict"] == "SAFE_TO_BID"
    assert ra_safe["ra_headroom_incl_gst"] > 0 and len(ra_safe["decrement_ladder"]) >= 2

    ra_loss = simulate_reverse_auction(sample_quote, min_margin_pct=4.0, competitor_l1_incl_gst=12000000.0, decrement_pct=0.5)
    assert ra_loss["l1_analysis"]["verdict"] == "WALK_AWAY_LOSS"
    print(f"[3/4] Reverse Auction (RA) Floor & L1 Simulator OK (Walk-away Floor = INR {ra_safe['walk_away_floor_incl_gst']:,.2f})")

    # ── 4. Formula-Preserving GePNIC BOQ Template Filler + Live REST APIs ────
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "BoQ1"
    ws.append(["Sl. No.", "Item Description", "Quantity", "Unit", "Basic Rate in Figures (INR)", "GST %", "Total Amount Without Taxes"])
    ws.append([1, "Supply of 11kV 3C x 185 sq.mm Aluminium XLPE Armoured Cable", 2000, "Mtr", None, None, "=C2*E2"])
    ws.append([2, "Supply of 33kV 3C x 400 sq.mm Aluminium XLPE Armoured Cable", 1000, "Mtr", None, None, "=C3*E3"])
    ws.append(["Total", "Grand Total", None, None, None, None, "=SUM(G2:G3)"])
    tpl_buf = io.BytesIO()
    wb.save(tpl_buf)
    tpl_bytes = tpl_buf.getvalue()

    filled_bytes, report = fill_boq_excel_template(tpl_bytes, sample_quote)
    assert report["rows_filled"] == 2, report
    wb_out = openpyxl.load_workbook(io.BytesIO(filled_bytes), data_only=False)
    ws_out = wb_out["BoQ1"]
    assert ws_out["E2"].value == 2520.0
    assert ws_out["E3"].value == 5760.0
    assert ws_out["F2"].value == 18.0
    assert ws_out["G2"].value == "=C2*E2", "Formula in G2 must be preserved!"
    assert ws_out["G4"].value == "=SUM(G2:G3)", "Grand total formula must be preserved!"

    # Test REST endpoints via FastAPI TestClient
    job = create_job(rfp_mock, "simulation", created_by="admin@bidops.local")
    job.status = "complete"
    job.selected_sku = sku_mock
    job.final_quote = sample_quote
    job.pqr_report = pqr_mock
    job.persist()

    with TestClient(app) as client:
        h_comm = _login(client, "commercial@bidops.local", "comm123")
        h_sales = _login(client, "sales@bidops.local", "sales123")

        r_q = client.get(f"/api/jobs/{job.job_id}/prebid-queries", headers=h_comm)
        assert r_q.status_code == 200 and r_q.json()["count"] >= 5

        r_qx = client.get(f"/api/jobs/{job.job_id}/export/prebid-queries", headers=h_comm)
        assert r_qx.status_code == 200 and len(r_qx.content) > 2000

        r_mto = client.post(
            "/api/mto/estimate",
            headers=h_comm,
            json={"description": "11kV 3C x 300 sq.mm Aluminium XLPE Armoured Cable", "length_m": 2500},
        )
        assert r_mto.status_code == 200 and r_mto.json()["cost_breakdown_inr_per_m"]["ex_works_unit_cost"] > 0

        r_ra = client.post(
            f"/api/jobs/{job.job_id}/ra-simulate",
            headers=h_comm,
            json={"min_margin_pct": 4.0, "competitor_l1_incl_gst": 14100000.0, "decrement_pct": 0.5},
        )
        assert r_ra.status_code == 200 and r_ra.json()["l1_analysis"]["verdict"] == "SAFE_TO_BID"

        # RBAC check: sales role cannot fill price BOQ template (403); commercial can (200)
        r_forbid = client.post(
            f"/api/jobs/{job.job_id}/fill-boq-template",
            headers=h_sales,
            files={"file": ("GePNIC_BOQ.xlsx", tpl_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        )
        assert r_forbid.status_code == 403

        r_fill = client.post(
            f"/api/jobs/{job.job_id}/fill-boq-template",
            headers=h_comm,
            files={"file": ("GePNIC_BOQ.xlsx", tpl_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        )
        assert r_fill.status_code == 200
        assert r_fill.headers.get("X-BOQ-Rows-Filled") == "2"

    print("[4/4] GePNIC BOQ Template Filler (Formula-Preserving) & v3.5 REST APIs OK")


if __name__ == "__main__":
    test_v35_bidding_tools()
    print("\nALL ENTERPRISE v3.5 BID-DESK TESTS PASSED (4/4)!")
