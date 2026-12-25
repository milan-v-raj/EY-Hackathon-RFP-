# tests/test_enterprise.py — Comprehensive Verification for Enterprise Options 2, 3, 6, 8 & 9
import io
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient

from backend.job_manager import _run_graph_sync, create_job
from backend.main import app
from src.pqr_agent import PQREligibilityAgent
from src.sales_agent import SalesAgent


def _login(client: TestClient, email: str, password: str) -> dict[str, str]:
    r = client.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, f"Login failed for {email}: {r.text}"
    token = r.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def run_enterprise_tests() -> None:
    with TestClient(app) as client:
        # ── OPTION 8: JWT Authentication, RBAC Enforcement & Audit Logs ──────
        assert client.get("/api/health").status_code == 200
        # Protected route must reject unauthenticated caller with 401
        assert client.get("/api/jobs").status_code == 401

        h_admin = _login(client, "admin@bidops.local", "admin123")
        h_sales = _login(client, "sales@bidops.local", "sales123")
        h_eng = _login(client, "engineer@bidops.local", "eng123")
        h_comm = _login(client, "commercial@bidops.local", "comm123")
        assert client.get("/api/auth/me", headers=h_eng).json()["user"]["role"] == "engineer"
        print("[1/6] Option 8 (JWT Auth & Multi-Role Sessions) OK")

        # ── OPTION 2: Standing Portal Scheduler & Vendor Email-Alert Parser ──
        st = client.get("/api/scheduler/status", headers=h_sales)
        assert st.status_code == 200 and "interval_minutes" in st.json()

        cfg = client.post(
            "/api/scheduler/config",
            headers=h_sales,
            json={"enabled": True, "interval_minutes": 180},
        )
        assert cfg.status_code == 200 and cfg.json()["interval_minutes"] == 180

        # Ingest GeM Bid Alert + Corrigendum Email Alert
        gem_res = client.post(
            "/api/tenders/email-ingest",
            headers=h_sales,
            json={
                "sender": "noreply@gem.gov.in",
                "subject": "[GeM] GEM/2026/B/9911223 — Supply of 11kV 3C x 300 sq.mm XLPE Armoured Cable",
                "body": "Bid No: GEM/2026/B/9911223\nOrganisation: NTPC Limited\nBid End Date: 2027-01-20\nEMD: Rs. 12,00,000",
            },
        )
        assert gem_res.status_code == 200
        assert gem_res.json()["tender"]["portal"] == "gem"
        assert gem_res.json()["tender"]["ref_no"] == "GEM/2026/B/9911223"

        corr_res = client.post(
            "/api/tenders/email-ingest",
            headers=h_sales,
            json={
                "sender": "eproc-alerts@nic.in",
                "subject": "CORRIGENDUM-1: Revised Due Date for GEM/2026/B/9911223",
                "body": "Corrigendum issued: Bid No: GEM/2026/B/9911223\nRevised Due Date: 2027-01-30\nPortal: https://bidplus.gem.gov.in/showbiddetail?bid_no=GEM/2026/B/9911223",
            },
        )
        assert corr_res.status_code == 200 and corr_res.json()["tender"]["corrigendum_detected"] is True
        print("[2/6] Option 2 (Standing Scheduler & GeM/Corrigendum Email Ingestion) OK")

        # ── OPTION 3: PQR Go/No-Go Engine & Certificate Vault ────────────────
        pqr_go = PQREligibilityAgent().evaluate({
            "title": "Supply of 33kV 3C x 400 sq.mm XLPE Armoured Power Cable (IS 7098-2)",
            "authority": "BSES Rajdhani",
            "pqr_summary": "OEM with BIS IS 7098-2 license, CPRI Type Test & Turnover >= Rs. 100 Crore",
        })
        assert pqr_go["decision"] in ("GO", "CONDITIONAL_GO") and pqr_go["score"] >= 80
        assert len(pqr_go["matched_certificates"]) >= 2

        pqr_nogo = PQREligibilityAgent().evaluate({
            "title": "Supply of 220kV 1C x 1200 sq.mm EHV XLPE Cable",
            "authority": "PGCIL",
            "pqr_summary": "Minimum annual turnover Rs. 2500 Crore required",
        })
        assert pqr_nogo["decision"] == "NO_GO" and pqr_nogo["score"] < 55

        # RBAC check: commercial cannot create certificate (403); engineer can (200)
        assert client.post(
            "/api/company/certificates",
            headers=h_comm,
            json={
                "cert_type": "BIS_LICENSE", "standard_code": "IS 9999",
                "title": "Unauthorized Test Cert", "issuing_body": "BIS",
                "certificate_no": "CM/L-TEST", "valid_until": "2029-01-01",
            },
        ).status_code == 403

        created_cert = client.post(
            "/api/company/certificates",
            headers=h_eng,
            json={
                "cert_type": "ERDA_TYPE_TEST", "standard_code": "IS 7098-2",
                "title": "ERDA Verification Test Cert", "issuing_body": "ERDA",
                "certificate_no": "ERDA/TEST/2026", "valid_until": "2029-06-30", "max_voltage_kv": 33.0,
            },
        )
        assert created_cert.status_code == 200
        cid = created_cert.json()["certificate"]["cert_id"]
        assert client.delete(f"/api/company/certificates/{cid}", headers=h_eng).status_code == 200
        print(f"[3/6] Option 3 (PQR Go/No-Go Engine & Vault RBAC CRUD) OK (33kV={pqr_go['decision']}, 220kV={pqr_nogo['decision']})")

        # ── OPTION 6: Interactive Commercial Workbench Repricing & RBAC ──────
        rfp = SalesAgent().load_mock_data()
        job = create_job(rfp, "simulation", created_by="sales@bidops.local")
        _run_graph_sync(job)
        assert job.status == "complete", f"Expected complete job, got {job.status} ({job.error})"
        orig_total = job.final_quote["grand_total_incl_gst"]

        # RBAC check: sales & engineer MUST be blocked (403) from commercial repricing!
        assert client.post(
            f"/api/jobs/{job.job_id}/reprice",
            headers=h_sales,
            json={"freight_distance_km": 500},
        ).status_code == 403
        assert client.post(
            f"/api/jobs/{job.job_id}/reprice",
            headers=h_eng,
            json={"freight_distance_km": 500},
        ).status_code == 403

        # Commercial role succeeds with per-line margin, LME metal rate, freight, credit days, EMD & PBG!
        rep = client.post(
            f"/api/jobs/{job.job_id}/reprice",
            headers=h_comm,
            json={
                "copper_inr_per_kg": 920.0,
                "aluminium_inr_per_kg": 250.0,
                "freight_distance_km": 600.0,
                "transit_insurance_pct": 0.4,
                "payment_credit_days": 60,
                "emd_amount_inr": 1000000.0,
                "pbg_pct": 3.0,
                "per_line_overrides": {
                    "1": {"margin_pct": 14.0, "discount_pct": 2.0, "quantity": 15000},
                    "2": {"margin_pct": 18.0, "discount_pct": 0.0, "quantity": 5000},
                },
            },
        )
        assert rep.status_code == 200, rep.text
        new_q = rep.json()["final_quote"]
        assert new_q["freight_cost"] > 0 and new_q["finance_cost"] > 0
        assert new_q["grand_total_incl_gst"] != orig_total
        print(
            f"[4/6] Option 6 (Interactive Commercial Repricing & RBAC) OK: "
            f"Freight=INR {new_q['freight_cost']:,.2f}, Finance=INR {new_q['finance_cost']:,.2f}, "
            f"Landed=INR {new_q['grand_total_incl_gst']:,.2f}"
        )

        # ── OPTION 3 (Submission ZIP) + OPTION 8 (Audit Trail Verification) ──
        zip_resp = client.get(f"/api/jobs/{job.job_id}/export/submission-zip", headers=h_comm)
        assert zip_resp.status_code == 200
        with zipfile.ZipFile(io.BytesIO(zip_resp.content)) as zf:
            names = zf.namelist()
            assert any(n.endswith(".xlsx") for n in names), names
            assert any(n.endswith(".docx") for n in names), names
            assert any("PQR_Scorecard" in n and n.endswith(".pdf") for n in names), names
            assert any(n.startswith("04_Certificates/") and n.endswith(".pdf") for n in names), names
        print(f"[5/6] Auto-Bundled Submission ZIP OK ({len(names)} files incl. BOQ, Proposal, PQR & Vault Certs)")

        # ── OPTION 9 (System Status, Worker, Postgres DDL & Docker Stack) ────
        sys_resp = client.get("/api/system/status", headers=h_admin)
        assert sys_resp.status_code == 200
        sdata = sys_resp.json()
        assert sdata["db_backend"] in ("SQLite WAL", "PostgreSQL + pgvector")
        assert sdata["event_bus"] in ("In-Memory AsyncIO", "Redis Pub/Sub + Queue")

        audit_resp = client.get("/api/audit-logs?limit=50", headers=h_admin)
        assert audit_resp.status_code == 200
        actions = {a["action"] for a in audit_resp.json()["items"]}
        for required_action in ("LOGIN_SUCCESS", "EMAIL_ALERT_INGESTED", "COMMERCIAL_REPRICED", "BID_EXPORTED", "RBAC_DENIED"):
            assert required_action in actions, f"Missing audit action: {required_action}"

        # Verify Option 9 production deployment files exist and are non-empty
        for f in ("src/pg_schema.sql", "backend/worker.py", "docker-compose.yml", "Dockerfile.backend", "Dockerfile.frontend", "frontend/nginx.conf"):
            assert (ROOT / f).exists() and (ROOT / f).stat().st_size > 100, f"Missing/empty {f}"
        import backend.worker  # noqa: F401
        print(f"[6/6] Option 9 (System Status, Worker, Audit Trail & Docker/PG/Redis Stack) OK! All Enterprise checks PASSED.")


if __name__ == "__main__":
    run_enterprise_tests()
