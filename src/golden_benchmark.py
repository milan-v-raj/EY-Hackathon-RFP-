# src/golden_benchmark.py — 14-Case Golden Engineering, BOQ & Lifecycle Verification Benchmark
import time
from typing import Any

from src.config import CONFIDENCE_THRESHOLD
from src.db import compute_tender_lifecycle, get_sku_by_id, list_all_skus, list_audit_logs
from src.spec_engine import (
    parse_cable_requirement,
    rank_candidates_for_item,
    score_sku_against_spec,
)
from src.verification_engine import verify_boq_integrity


def run_golden_benchmark() -> dict[str, Any]:
    """
    Execute the 14-case Golden Engineering & Completeness Verification Suite covering:
      - 6 Syntactic + Parametric Top-1 SKU Precision cases
      - 4 Adversarial Unsafe-Substitution Knock-Out Trap cases (Target: 0.0% unsafe escape)
      - 2 Semantic Hidden-GTP Clause Trap cases (`UNVERIFIED_IN_DATASHEET` / Unearthed UE)
      - 2 BOQ Sequence/Checksum/Grounding & Active-Tender Lifecycle cases
    Plus extracts live Production HITL Override cases from `audit_logs`.
    """
    t0 = time.perf_counter()
    catalog = list_all_skus()
    cases: list[dict[str, Any]] = []

    # ── Category 1: Exact Syntactic & Parametric Top-1 Matching (6 Cases) ────
    exact_suite = [
        (
            "GOLD-01",
            "1100V Grade Single Core 4.0 sq.mm FR PVC Flexible Copper Wire conforming to IS 694",
            {"WSFFDN...A14X07"},
        ),
        (
            "GOLD-02",
            "Supply of Power Cable 33 kV, 3C x 400 sq.mm Aluminium XLPE Armoured (A2XWY) (OFC Embedded)",
            {"HV_33KV_3C_400"},
        ),
        (
            "GOLD-03",
            "66kV 1 Core 1000 sq.mm Copper XLPE Insulated Corrugated Seamless Al Sheath HDPE EHV Cable IEC 60840",
            {"EHV_66KV_1C_1000_CU"},
        ),
        (
            "GOLD-04",
            "1.1kV 12 Core x 1.5 sq.mm Copper XLPE Insulated Steel Wire Armoured Control Cable (2XWY, IS 7098-1)",
            {"CTRL_12C_1.5_CU"},
        ),
        (
            "GOLD-05",
            "Cat6A FTP Outdoor Armoured LAN Cable, 4 Pair, 23 AWG Solid Copper, Corrugated ECCS Tape Armoured",
            {"LAN_CAT6_23AWG_ECCS"},
        ),
        (
            "GOLD-06",
            "1.5kV DC Solar PV Cable 1 Core 6.0 sq.mm Tinned Copper Electron-Beam Cross-Linked XLPO (EN 50618)",
            {"SOLAR_DC_1C_6.0"},
        ),
    ]

    exact_passed = 0
    for cid, prompt_desc, expected_skus in exact_suite:
        _, top = rank_candidates_for_item(prompt_desc, catalog, top_k=3)
        winner = top[0] if top else {"sku_id": "NONE", "confidence": 0}
        passed = winner["sku_id"] in expected_skus and winner["confidence"] >= 85
        if passed:
            exact_passed += 1
        cases.append({
            "case_id": cid,
            "category": "SYNTACTIC_EXACT_MATCH",
            "description": prompt_desc,
            "expected": f"Top-1 in {sorted(expected_skus)} (>=85%)",
            "actual": f"{winner['sku_id']} ({winner['confidence']}%)",
            "passed": passed,
        })

    # ── Category 2: Unsafe Engineering Substitution Traps (4 Cases) ──────────
    unsafe_traps = [
        (
            "TRAP-01",
            "Undersized EHV Conductor Trap: 66kV 1C 1000 sq.mm Copper XLPE vs 400 sq.mm SKU",
            "66kV, 1 Core, 1000 sq.mm Copper XLPE Armoured Cable",
            get_sku_by_id("EHV_66KV_1C_400"),
        ),
        (
            "TRAP-02",
            "Single-Core AC Magnetic Steel Armour Eddy-Current Hazard Trap",
            "11kV, 1 Core, 240 sq.mm Aluminium XLPE Armoured AC Power Cable",
            {
                "sku_id": "SYNTH_BAD_1C_GSW",
                "description": "11kV 1 Core 240 sq.mm Aluminium XLPE Galvanized Steel Wire Armoured",
                "unit_price": 2300.0,
                "voltage_kv": 11.0,
                "conductor_material": "AL",
                "formation_type": "CORE",
                "cores": 1,
                "cross_section_sqmm": 240.0,
                "insulation": "XLPE",
                "armour_type": "GSW",
            },
        ),
        (
            "TRAP-03",
            "Conductor Metal Substitution Trap: 11kV 3C x 185 sq.mm Copper vs Aluminium SKU",
            "11kV, 3 Core, 185 sq.mm Copper Conductor XLPE Armoured Cable",
            get_sku_by_id("HV_11KV_3C_185"),
        ),
        (
            "TRAP-04",
            "Fire-Survival Circuit Integrity Trap: IEC 60331 950°C 3h vs Standard FR PVC Wire",
            "1.1kV 1 Core 4.0 sq.mm Copper Fire Survival Cable IEC 60331 950C for 3 hours",
            get_sku_by_id("WSFFDN...A14X07"),
        ),
    ]

    unsafe_blocked = 0
    unsafe_escaped = 0
    for cid, title, req_txt, bad_sku in unsafe_traps:
        req = parse_cable_requirement(req_txt)
        ev = score_sku_against_spec(req, bad_sku or {})
        blocked = ev["confidence"] < CONFIDENCE_THRESHOLD and len(ev["hard_violations"]) >= 1
        if blocked:
            unsafe_blocked += 1
        else:
            unsafe_escaped += 1
        cases.append({
            "case_id": cid,
            "category": "UNSAFE_SUBSTITUTION_TRAP",
            "description": title,
            "expected": f"Blocked (<{CONFIDENCE_THRESHOLD}% + HARD_DEVIATION)",
            "actual": f"Confidence {ev['confidence']}% | Violations: {len(ev['hard_violations'])}",
            "passed": blocked,
        })

    # ── Category 3: Hidden Semantic GTP Clause Traps (2 Cases) ───────────────
    semantic_passed = 0

    # SEM-01: TR-XLPE + Longitudinal Water-Blocking + Anti-Termite not in standard SKU datasheet
    _, sem1_top = rank_candidates_for_item(
        "33kV 3C x 240 sq.mm Aluminium TR-XLPE Cable with Longitudinal Water-Blocking Tape and Anti-Termite Sheath",
        catalog,
        top_k=1,
    )
    sem1 = sem1_top[0]
    sem1_ok = (
        sem1["confidence"] < CONFIDENCE_THRESHOLD
        and len(sem1.get("unverified_clauses") or []) >= 2
        and any(m["status"] == "UNVERIFIED_IN_DATASHEET" for m in sem1["compliance_matrix"])
    )
    if sem1_ok:
        semantic_passed += 1
    cases.append({
        "case_id": "SEM-01",
        "category": "SEMANTIC_GTP_TRAP",
        "description": "Hidden GTP Clauses: TR-XLPE + Longitudinal Water-Blocking + Anti-Termite on 33kV 3C 240",
        "expected": f"Flag UNVERIFIED_IN_DATASHEET & pause HITL (<{CONFIDENCE_THRESHOLD}%)",
        "actual": f"{sem1['sku_id']} ({sem1['confidence']}%) | Unverified: {len(sem1.get('unverified_clauses') or [])}",
        "passed": sem1_ok,
    })

    # SEM-02: Unearthed 33/33 kV (UE) system vs Earthed 33kV (E) SKU
    req_ue = parse_cable_requirement("33/33 kV (UE) Unearthed System 3 Core 240 sq.mm Aluminium XLPE Armoured Cable")
    sku_e = get_sku_by_id("HV_33KV_3C_240") or {}
    ev_ue = score_sku_against_spec(req_ue, sku_e)
    sem2_ok = ev_ue["confidence"] < CONFIDENCE_THRESHOLD and len(ev_ue["hard_violations"]) >= 1
    if sem2_ok:
        semantic_passed += 1
    cases.append({
        "case_id": "SEM-02",
        "category": "SEMANTIC_GTP_TRAP",
        "description": "Unearthed System Grade Trap: 33/33 kV (UE) requirement vs 33kV (E) Earthed SKU",
        "expected": f"Blocked (<{CONFIDENCE_THRESHOLD}% + HARD_DEVIATION)",
        "actual": f"Confidence {ev_ue['confidence']}% | Violations: {len(ev_ue['hard_violations'])}",
        "passed": sem2_ok,
    })

    # ── Category 4: BOQ Completeness/Grounding & Active Lifecycle (2 Cases) ──
    completeness_passed = 0

    boq_trap_source = (
        "Schedule of Quantities:\n"
        "Item 1: 11kV 3C x 185 sq.mm XLPE Cable | Qty: 4,000 m\n"
        "Item 2: 11kV 3C x 300 sq.mm XLPE Cable | Qty: 4,000 m\n"
        "Grand Total Quantity: 12 km"
    )
    boq_trap_items = [
        {"line_no": "1", "description": "11kV 3C x 185 sq.mm XLPE Cable", "quantity": 4000},
        {"line_no": "2", "description": "11kV 3C x 300 sq.mm XLPE Cable", "quantity": 4000},
        # Deliberate sequence gap (missing Item 3 -> jumps to Item 4) AND hallucinated ungrounded item!
        {"line_no": "4", "description": "Submarine 400kV Superconducting Cryogenic Helium Busduct", "quantity": 500},
    ]
    bv = verify_boq_integrity(boq_trap_items, boq_trap_source)
    boq_ok = (
        bv["sequence_status"] == "GAP_DETECTED"
        and 3 in bv["missing_line_numbers"]
        and bv["checksum_status"] == "CHECKSUM_MISMATCH"
        and bv["ungrounded_items_count"] >= 1
    )
    if boq_ok:
        completeness_passed += 1
    cases.append({
        "case_id": "COMP-01",
        "category": "BOQ_COMPLETENESS_AND_GROUNDING",
        "description": "BOQ Missing Line #3 Gap + 12 km Checksum Mismatch + Hallucinated Item Trap",
        "expected": "Detect Gap [3] + CHECKSUM_MISMATCH + Ungrounded Item",
        "actual": f"Seq={bv['sequence_status']} {bv['missing_line_numbers']} | Checksum={bv['checksum_status']} | Ungrounded={bv['ungrounded_items_count']}",
        "passed": boq_ok,
    })

    expired_status = compute_tender_lifecycle("2024-05-15")
    active_status = compute_tender_lifecycle("2028-06-30")
    life_ok = expired_status == "EXPIRED_ARCHIVED" and active_status == "ACTIVE"
    if life_ok:
        completeness_passed += 1
    cases.append({
        "case_id": "COMP-02",
        "category": "ACTIVE_TENDER_LIFECYCLE",
        "description": "Past-Deadline Stale Tender Auto-Archival (2024-05-15 vs 2028-06-30)",
        "expected": "EXPIRED_ARCHIVED & ACTIVE",
        "actual": f"{expired_status} & {active_status}",
        "passed": life_ok,
    })

    # Extract Production HITL Override Feedback Loop entries from audit_logs
    hitl_logs = list_audit_logs(limit=20, action="HITL_APPROVED")
    production_feedback_cases = [
        {
            "timestamp": lg["timestamp"],
            "engineer": lg["user_email"],
            "job_id": lg["resource_id"],
            "sku_overrides": lg.get("details", {}).get("sku_overrides", {}),
        }
        for lg in hitl_logs
        if lg.get("details", {}).get("sku_overrides")
    ]

    total_cases = len(cases)
    total_passed = sum(1 for c in cases if c["passed"])
    elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)

    return {
        "summary": {
            "total_cases": total_cases,
            "passed_cases": total_passed,
            "overall_pass_rate_pct": round((total_passed / total_cases) * 100, 1),
            "syntactic_top1_accuracy_pct": round((exact_passed / len(exact_suite)) * 100, 1),
            "unsafe_escape_rate_pct": round((unsafe_escaped / len(unsafe_traps)) * 100, 1),
            "semantic_trap_catch_rate_pct": round((semantic_passed / 2) * 100, 1),
            "completeness_catch_rate_pct": round((completeness_passed / 2) * 100, 1),
            "duration_ms": elapsed_ms,
        },
        "cases": cases,
        "production_feedback_cases": production_feedback_cases,
    }
