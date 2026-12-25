# tests/test_verification.py — End-to-End Verification Suite for Completeness, Exclusivity & Semantic GTP Proofs
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import openpyxl
from fastapi.testclient import TestClient

from backend.main import app
from setup_sql import ensure_db_initialized
from src.db import (
    get_connection,
    list_rejected_tenders,
    list_tender_feed,
    record_rejected_tender,
    upsert_tender_feed,
)
from src.document_parser import TenderDocumentParser, deduplicate_boq_items
from src.golden_benchmark import run_golden_benchmark
from src.verification_engine import verify_boq_integrity


def _login(client: TestClient, email: str, password: str) -> dict[str, str]:
    r = client.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, f"Login failed for {email}: {r.text}"
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_all_verification_layers() -> None:
    ensure_db_initialized()

    # ── 1. Golden 14-Case Benchmark Suite (Syntactic, Unsafe Traps, Semantic GTP, Completeness) ──
    bench = run_golden_benchmark()
    summary = bench["summary"]
    failed_cases = [c for c in bench["cases"] if not c["passed"]]
    assert not failed_cases, f"Golden benchmark cases failed: {failed_cases}"
    assert summary["total_cases"] == 14
    assert summary["passed_cases"] == 14
    assert summary["overall_pass_rate_pct"] == 100.0
    assert summary["syntactic_top1_accuracy_pct"] == 100.0
    assert summary["unsafe_escape_rate_pct"] == 0.0
    assert summary["semantic_trap_catch_rate_pct"] == 100.0
    assert summary["completeness_catch_rate_pct"] == 100.0
    print(f"[1/4] Golden 14-Case Benchmark Suite OK (14/14 passed in {summary['duration_ms']} ms, 0.0% unsafe escape)")

    # ── 2. Active-Tender Lifecycle Archival & Excluded-Portal-Listings Audit Log ──
    upsert_tender_feed({
        "tender_id": "TEST_EXPIRED_2023",
        "ref_no": "TEST/EXP/2023",
        "title": "Expired 11kV XLPE Power Cable Tender",
        "authority": "Test Utility",
        "portal": "ntpc",
        "url": "https://example.org/expired-cable-2023",
        "deadline": "2023-04-10",
        "relevance_score": 85,
    })
    record_rejected_tender(
        portal="rites",
        title="Civil Construction of Staff Quarters Building at Bilaspur",
        url="https://example.org/civil-quarters",
        reason="0 cable domain keywords; civil works exclusion",
        score=0,
    )

    active_feed = list_tender_feed(active_only=True)
    all_feed = list_tender_feed(active_only=False)
    assert all(t["tender_id"] != "TEST_EXPIRED_2023" for t in active_feed), "Expired tender leaked into active_only feed!"
    expired_row = next((t for t in all_feed if t["tender_id"] == "TEST_EXPIRED_2023"), None)
    assert expired_row is not None and expired_row["lifecycle_status"] == "EXPIRED_ARCHIVED"

    rejected = list_rejected_tenders(limit=20)
    assert any("Civil Construction of Staff Quarters" in r["title"] for r in rejected)
    print("[2/4] Active-Tender Lifecycle Filtering & Rejected-Listings Audit Log OK")

    # ── 3. Excel BOQ Completeness: Excluded Non-Cable Rows, Sequence Gap, Checksum & Grounding ──
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "BOQ Schedule"
    ws.append(["Sl. No.", "Item Description", "Quantity", "Unit"])
    ws.append(["1", "Supply of 11kV 3C x 185 sq.mm Aluminium XLPE Armoured Cable (IS 7098-2)", 5000, "Meters"])
    ws.append(["2", "Supply of 11kV 3C x 300 sq.mm Aluminium XLPE Armoured Cable (IS 7098-2)", 3000, "Meters"])
    ws.append(["3", "Supply & Erection of 33/11kV 10 MVA Power Transformer with OLTC", 2, "Nos"])
    ws.append(["4", "Supply of 33kV 3C x 400 sq.mm Aluminium XLPE Armoured Cable (IS 7098-2)", 4000, "Meters"])
    ws.append(["Total", "Grand Total Cable Route Quantity", 12000, "Meters"])

    with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as tf:
        xlsx_path = Path(tf.name)
    wb.save(xlsx_path)

    try:
        parsed = TenderDocumentParser().parse(str(xlsx_path))
        boq_items = deduplicate_boq_items(parsed["boq_items"])
        excluded_rows = parsed["excluded_rows"]
        source_corpus = "\n".join([
            parsed.get("header_text", ""),
            parsed.get("boq_text", ""),
            parsed.get("tech_text", ""),
            parsed.get("comm_text", ""),
        ])
        bv = verify_boq_integrity(
            boq_items=boq_items,
            source_text=source_corpus,
            grid_items=parsed["boq_items"],
            excluded_rows=excluded_rows,
            stated_total_m=parsed.get("stated_total_m"),
            coverage_stats=parsed.get("coverage_stats"),
        )

        assert len(boq_items) == 3, f"Expected 3 cable items, got {len(boq_items)}: {boq_items}"
        assert any("Transformer" in er["description"] for er in excluded_rows), f"Expected Transformer in excluded_rows: {excluded_rows}"
        assert bv["checksum_status"] == "CHECKSUM_MATCH", f"Expected CHECKSUM_MATCH, got {bv}"
        assert bv["stated_total_m"] == 12000 and bv["extracted_total_m"] == 12000
        assert bv["sequence_status"] == "GAP_DETECTED" and 3 in bv["missing_line_numbers"]
        assert bv["ungrounded_items_count"] == 0
        assert all(it.get("verbatim_verified") is True for it in boq_items)
        print("[3/4] BOQ Sequence Continuity, Grand-Total Checksum, Verbatim Grounding & Excluded-Row Capture OK")
    finally:
        xlsx_path.unlink(missing_ok=True)

    # ── 4. Verification REST API Endpoints & RBAC Audit Logging ──
    with TestClient(app) as client:
        h_eng = _login(client, "engineer@bidops.local", "eng123")
        h_comm = _login(client, "commercial@bidops.local", "comm123")

        r_get = client.get("/api/verification/benchmark", headers=h_eng)
        assert r_get.status_code == 200
        assert r_get.json()["summary"]["passed_cases"] == 14

        r_post = client.post("/api/verification/benchmark", headers=h_eng)
        assert r_post.status_code == 200
        assert r_post.json()["summary"]["unsafe_escape_rate_pct"] == 0.0

        r_rej = client.get("/api/verification/rejected-tenders?limit=15", headers=h_eng)
        assert r_rej.status_code == 200 and len(r_rej.json()["items"]) >= 1

        # RBAC: commercial role cannot mutate tender lifecycle archival (403)
        assert client.post("/api/verification/reverify-tenders", headers=h_comm).status_code == 403

        r_rev = client.post("/api/verification/reverify-tenders", headers=h_eng)
        assert r_rev.status_code == 200
        assert r_rev.json()["archived_count"] >= 1

        r_tenders_active = client.get("/api/tenders?active_only=true", headers=h_eng)
        assert r_tenders_active.status_code == 200
        assert all(t["tender_id"] != "TEST_EXPIRED_2023" for t in r_tenders_active.json()["items"])
        print("[4/4] Verification REST Endpoints (/benchmark, /rejected-tenders, /reverify-tenders) & RBAC OK")

    # Clean up test fixture tender row
    conn = get_connection()
    try:
        conn.execute("DELETE FROM tender_feed WHERE tender_id = ?", ("TEST_EXPIRED_2023",))
        conn.commit()
    finally:
        conn.close()


if __name__ == "__main__":
    test_all_verification_layers()
    print("\nALL VERIFICATION TESTS PASSED (4/4)!")
