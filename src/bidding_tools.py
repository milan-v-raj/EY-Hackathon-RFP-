# src/bidding_tools.py — Real-World Bid-Desk Tools (v3.5)
# 1. Pre-Bid Query Generator (+ Excel Export)
# 2. Make-to-Order (MTO) Parametric Cable BOM & Cost Estimator (IS 8130 / IS 7098)
# 3. Reverse Auction (RA) Floor-Price & Live L1 Simulator
# 4. Official GePNIC / Utility Excel BOQ Template Filler (Formula-Preserving)
import io
import math
import re
from pathlib import Path
from typing import Any, Optional

import openpyxl
from openpyxl.styles import PatternFill
import xlsxwriter

from src.config import EXPORTS_PATH, LME_ALUMINIUM_INR_PER_KG, LME_COPPER_INR_PER_KG
from src.spec_engine import parse_cable_requirement
from src.verification_engine import SEMANTIC_GTP_CLAUSES


# ── 1. Formal Pre-Bid Query Generator ────────────────────────────────────────

def generate_prebid_queries(
    rfp_data: dict[str, Any],
    selected_sku: list[dict[str, Any]],
    pqr_report: Optional[dict[str, Any]] = None,
) -> list[dict[str, Any]]:
    """
    Auto-draft structured utility Pre-Bid Queries from:
      - UNVERIFIED_IN_DATASHEET semantic GTP clauses
      - HARD_DEVIATION / MINOR_DEVIATION engineering mismatches
      - Adversarial GTP Critic FLAGGED_RISK warnings
      - BOQ Completeness / Sequence Gap / Checksum Mismatch / Scanned-Page issues
      - PQR eligibility gaps (WARN / FAIL)
    """
    queries: list[dict[str, Any]] = []
    seen_keys: set[str] = set()

    def _add(
        clause_ref: str,
        category: str,
        issue: str,
        query_text: str,
        requested_clarification: str,
        priority: str,
    ) -> None:
        sig = f"{category}:{clause_ref}:{issue[:50]}".lower()
        if sig in seen_keys:
            return
        seen_keys.add(sig)
        queries.append({
            "query_no": len(queries) + 1,
            "clause_ref": clause_ref,
            "category": category,
            "tender_issue": issue,
            "bidder_query": query_text,
            "requested_clarification": requested_clarification,
            "priority": priority,
        })

    # A. BOQ Completeness & Integrity Issues (Sequence Gaps / Checksums / OCR)
    bv = rfp_data.get("boq_verification") or {}
    if bv.get("sequence_status") == "GAP_DETECTED" and bv.get("missing_line_numbers"):
        missing_str = ", ".join(str(x) for x in bv["missing_line_numbers"])
        _add(
            clause_ref="Schedule of Quantities (BOQ)",
            category="BOQ_COMPLETENESS",
            issue=f"BOQ line-item numbering gap detected (missing serial no.: {missing_str})",
            query_text=(
                f"In the published Schedule of Quantities, serial number(s) {missing_str} are missing or "
                f"belong to non-cable scopes. Please confirm whether bidders are required to quote only the "
                f"listed cable items or if an addendum BOQ will be issued."
            ),
            requested_clarification="Confirm final BOQ item list and issue revised Excel BOQ if applicable.",
            priority="HIGH",
        )
    if bv.get("checksum_status") == "CHECKSUM_MISMATCH":
        _add(
            clause_ref="Schedule of Quantities (BOQ Totals)",
            category="BOQ_COMPLETENESS",
            issue=(
                f"Stated total quantity ({bv.get('stated_total_m', 0):,} m) differs from sum of line items "
                f"({bv.get('extracted_total_m', 0):,} m)"
            ),
            query_text=(
                f"The grand total length stated in the NIT ({bv.get('stated_total_m', 0):,} m) does not tally "
                f"with the sum of individual cable line items ({bv.get('extracted_total_m', 0):,} m). "
                f"Please clarify the authoritative quantities for commercial evaluation."
            ),
            requested_clarification="Issue corrigendum reconciling line-item quantities with grand total.",
            priority="CRITICAL",
        )
    if (bv.get("unreadable_scanned_pages") or 0) > 0:
        _add(
            clause_ref="NIT / Technical Drawings",
            category="DOCUMENT_CLARITY",
            issue=f"{bv['unreadable_scanned_pages']} scanned image page(s) in tender PDF lack machine-readable text",
            query_text=(
                "Certain specification/drawing annexure pages in the tender PDF are low-resolution scans. "
                "Please upload searchable PDF or editable Excel GTP/BOQ sheets on the portal."
            ),
            requested_clarification="Upload clear searchable technical annexures & editable BOQ.",
            priority="MEDIUM",
        )

    # B. Line-Item GTP Unverified Clauses, Hard/Minor Deviations & Critic Flags
    for idx, item in enumerate(selected_sku or [], start=1):
        line_no = str(item.get("line_no") or idx)
        citation = item.get("citation") or f"BOQ Line {line_no}"
        desc = str(item.get("rfp_item_name") or "")[:140]
        offered_sku = str(item.get("selected_sku") or "N/A")

        for m in item.get("compliance_matrix") or []:
            st = m.get("status")
            param = str(m.get("parameter") or "Technical Spec")
            req_val = str(m.get("required") or "")
            off_val = str(m.get("offered") or "")

            if st == "UNVERIFIED_IN_DATASHEET":
                _add(
                    clause_ref=f"BOQ Line {line_no} ({citation})",
                    category="TECHNICAL_GTP",
                    issue=f"Unverified special clause '{param}' on '{desc}'",
                    query_text=(
                        f"For BOQ Line {line_no} ({desc}), the GTP references '{param}' ({req_val}). "
                        f"Please clarify the exact acceptance standard/test method required and confirm whether "
                        f"type test certificates for this special feature may be submitted post-award during "
                        f"manufacturing clearance."
                    ),
                    requested_clarification=(
                        f"Confirm governing IS/IEC test clause for {param} and allow post-LOA type-test submission "
                        f"or confirm standard IS 7098 equivalent acceptability."
                    ),
                    priority="CRITICAL",
                )
            elif st == "HARD_DEVIATION":
                _add(
                    clause_ref=f"BOQ Line {line_no} ({citation})",
                    category="TECHNICAL_DEVIATION",
                    issue=f"Hard specification constraint on {param}: Required {req_val} vs Standard SKU {off_val}",
                    query_text=(
                        f"For BOQ Line {line_no} ({desc}), tender specifies {param} as '{req_val}'. "
                        f"Please confirm whether our nearest proven catalog design ({offered_sku}: {off_val}) "
                        f"is technically acceptable or if Make-to-Order (MTO) custom manufacturing is mandatory "
                        f"with extended delivery lead time."
                    ),
                    requested_clarification=f"Clarify acceptability of {off_val} or confirm MTO delivery extension (14–16 weeks).",
                    priority="CRITICAL",
                )
            elif st == "MINOR_DEVIATION":
                _add(
                    clause_ref=f"BOQ Line {line_no} ({citation})",
                    category="TECHNICAL_DEVIATION",
                    issue=f"Minor GTP variance on {param}: Required {req_val} vs Offered {off_val}",
                    query_text=(
                        f"For BOQ Line {line_no}, kindly confirm acceptability of our standard offered "
                        f"construction ({param}: {off_val}) in lieu of '{req_val}' without commercial loading."
                    ),
                    requested_clarification=f"Confirm technical equivalence of {off_val}.",
                    priority="MEDIUM",
                )

        if item.get("critic_verdict") == "FLAGGED_RISK" and item.get("critic_finding"):
            _add(
                clause_ref=f"BOQ Line {line_no} ({citation})",
                category="TECHNICAL_GTP",
                issue=f"Hidden engineering risk identified: {str(item['critic_finding'])[:160]}",
                query_text=(
                    f"Regarding BOQ Line {line_no} ({desc}), our technical review noted: "
                    f"{item['critic_finding']}. Kindly confirm exact design parameters required in the final GTP."
                ),
                requested_clarification="Provide explicit GTP parameter limits in Pre-Bid Minutes.",
                priority="HIGH",
            )

    # C. PQR / Commercial Eligibility Queries
    if pqr_report:
        for chk in pqr_report.get("checks") or []:
            if chk.get("status") in ("FAIL", "WARN"):
                _add(
                    clause_ref="Pre-Qualification Requirements (PQR)",
                    category="COMMERCIAL_PQR",
                    issue=f"{chk.get('criterion')}: Required '{chk.get('required')}' (Current: {chk.get('company_status')})",
                    query_text=(
                        f"With reference to PQR clause '{chk.get('criterion')}' ({chk.get('required')}), "
                        f"kindly clarify whether equivalent valid CPRI/ERDA type test reports / Make-in-India "
                        f"OEM credentials or consortium/JV experience will be considered compliant."
                    ),
                    requested_clarification="Confirm eligibility relaxation / acceptable documentary equivalence.",
                    priority="HIGH" if chk.get("status") == "FAIL" else "MEDIUM",
                )

    # Always include a standard commercial clarification if zero technical issues were found
    if not queries:
        _add(
            clause_ref="Commercial Terms & Price Variation",
            category="COMMERCIAL_TERMS",
            issue="IEEMA Price Variation Clause (PVC) & Delivery Schedule Confirmation",
            query_text=(
                "Please confirm whether IEEMA Price Variation formula applies for copper/aluminium metal "
                "fluctuations between bid submission and dispatch, and confirm standard non-returnable "
                "drum length tolerance (±5%)."
            ),
            requested_clarification="Confirm applicable IEEMA base month and ±5% drum length tolerance.",
            priority="LOW",
        )

    return queries


def export_prebid_queries_xlsx(
    job_id: str,
    rfp_data: dict[str, Any],
    queries: list[dict[str, Any]],
) -> Path:
    """Export formal utility-ready Pre-Bid Query Schedule (.xlsx)."""
    out_path = Path(EXPORTS_PATH) / f"PreBid_Queries_{job_id[:8]}.xlsx"
    wb = xlsxwriter.Workbook(str(out_path))
    ws = wb.add_worksheet("Pre-Bid Queries")

    title_fmt = wb.add_format({"bold": True, "font_size": 13, "font_color": "#0F172A"})
    hdr_fmt = wb.add_format({
        "bold": True, "bg_color": "#1E293B", "font_color": "#FFFFFF",
        "border": 1, "text_wrap": True, "valign": "vcenter",
    })
    cell_fmt = wb.add_format({"border": 1, "text_wrap": True, "valign": "top"})
    crit_fmt = wb.add_format({"border": 1, "bold": True, "bg_color": "#FEE2E2", "font_color": "#991B1B", "align": "center", "valign": "vcenter"})
    high_fmt = wb.add_format({"border": 1, "bold": True, "bg_color": "#FEF3C7", "font_color": "#92400E", "align": "center", "valign": "vcenter"})
    med_fmt = wb.add_format({"border": 1, "bold": True, "bg_color": "#E0E7FF", "font_color": "#3730A3", "align": "center", "valign": "vcenter"})
    low_fmt = wb.add_format({"border": 1, "bg_color": "#DCFCE7", "font_color": "#166534", "align": "center", "valign": "vcenter"})

    ws.write(0, 0, f"FORMAL PRE-BID QUERIES — {rfp_data.get('title', 'Cable Tender')}", title_fmt)
    ws.write(1, 0, f"Authority: {rfp_data.get('authority', 'N/A')} | Ref: {rfp_data.get('tender_ref_no', 'N/A')} | Due: {rfp_data.get('deadline', 'N/A')}")

    headers = [
        "Sl. No.", "Tender Clause / Citation", "Category",
        "Identified Ambiguity / Deviation", "Bidder Pre-Bid Query",
        "Requested Clarification / Resolution", "Priority",
    ]
    ws.set_row(3, 24)
    for col, h in enumerate(headers):
        ws.write(3, col, h, hdr_fmt)

    for r_idx, q in enumerate(queries, start=4):
        ws.write(r_idx, 0, q["query_no"], cell_fmt)
        ws.write(r_idx, 1, q["clause_ref"], cell_fmt)
        ws.write(r_idx, 2, q["category"], cell_fmt)
        ws.write(r_idx, 3, q["tender_issue"], cell_fmt)
        ws.write(r_idx, 4, q["bidder_query"], cell_fmt)
        ws.write(r_idx, 5, q["requested_clarification"], cell_fmt)
        prio = q.get("priority", "MEDIUM")
        p_fmt = {"CRITICAL": crit_fmt, "HIGH": high_fmt, "MEDIUM": med_fmt, "LOW": low_fmt}.get(prio, cell_fmt)
        ws.write(r_idx, 6, prio, p_fmt)

    ws.set_column(0, 0, 8)
    ws.set_column(1, 1, 24)
    ws.set_column(2, 2, 18)
    ws.set_column(3, 3, 34)
    ws.set_column(4, 4, 48)
    ws.set_column(5, 5, 38)
    ws.set_column(6, 6, 12)
    wb.close()
    return out_path


# ── 2. Make-to-Order (MTO) Parametric Cable BOM & Cost Estimator ─────────────

def _nominal_insulation_thickness_mm(voltage_kv: float, area_sqmm: float, unearthed: bool = False) -> float:
    """IS 7098-1/2 & IEC 60840 nominal XLPE/PVC radial insulation thickness (mm)."""
    if voltage_kv >= 132:
        return 18.0
    if voltage_kv >= 66:
        return 13.0
    if voltage_kv >= 33:
        return 10.5 if unearthed else 8.8
    if voltage_kv >= 22:
        return 6.2 if unearthed else 5.5
    if voltage_kv >= 11:
        return 4.5 if unearthed else 3.6
    if voltage_kv >= 6.6:
        return 2.8
    # 1.1 kV LT cable per IS 7098-1
    if area_sqmm <= 16:
        return 0.7
    if area_sqmm <= 50:
        return 1.0
    if area_sqmm <= 150:
        return 1.4
    if area_sqmm <= 300:
        return 1.8
    return 2.2


def estimate_mto_cable_cost(
    description: str,
    copper_inr_per_kg: float = LME_COPPER_INR_PER_KG,
    aluminium_inr_per_kg: float = LME_ALUMINIUM_INR_PER_KG,
    length_m: int = 1000,
    margin_pct: float = 18.0,
    overrides: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """
    Engineering Make-to-Order (MTO) cable BOM & Ex-Works Cost Estimator based on
    IS 8130 conductor densities, IS 7098-1/2 insulation/sheath geometry, and live LME metal rates.
    """
    req = parse_cable_requirement(description)
    ov = overrides or {}
    text_low = description.lower()

    voltage_kv = float(ov.get("voltage_kv") or req.get("voltage_kv") or 1.1)
    cores = int(ov.get("cores") or req.get("cores") or 3)
    if req.get("formation_type") == "PAIR":
        cores = max(2, cores * 2)
    area_sqmm = float(ov.get("cross_section_sqmm") or req.get("cross_section_sqmm") or 25.0)
    conductor = str(ov.get("conductor_material") or req.get("conductor_material") or ("AL" if voltage_kv >= 11 and area_sqmm >= 95 else "CU")).upper()
    insulation = str(ov.get("insulation") or req.get("insulation") or ("XLPE" if voltage_kv >= 3.3 else "XLPE")).upper()
    armour = str(ov.get("armour_type") or req.get("armour_type") or ("AWA" if (cores == 1 and voltage_kv >= 3.3) else ("GSW" if voltage_kv >= 1.1 else "UNARMOURED"))).upper()

    # Detect special semantic features
    special_features: list[str] = []
    for clause_label, req_pat, _pos_pat, _neg_pat in SEMANTIC_GTP_CLAUSES:
        if re.search(req_pat, text_low, re.IGNORECASE):
            special_features.append(clause_label)

    is_tr_xlpe = any("TR-XLPE" in f for f in special_features) or "tr-xlpe" in text_low
    is_unearthed = any("Unearthed" in f for f in special_features)
    is_water_blocked = any("Water-Blocking" in f for f in special_features)
    is_ofc = any("OFC" in f for f in special_features)
    is_fire_survival = any("Fire-Survival" in f for f in special_features)
    is_anti_termite = any("Anti-Termite" in f for f in special_features)
    is_lszh = any("LSZH" in f for f in special_features) or "lszh" in text_low
    is_csas = any("Corrugated" in f for f in special_features) or voltage_kv >= 66

    # Enforce physics: Single-core AC >= 3.3kV MUST use non-magnetic Aluminium armour/sheath
    if cores == 1 and voltage_kv >= 3.3 and armour in ("GSW", "GSF"):
        armour = "CSAS" if voltage_kv >= 66 else "AWA"

    # 1. Conductor Metal Weight (kg/km) — IS 8130
    cond_density = 8.89 if conductor == "CU" else 2.703
    lay_factor = 1.02 if cores == 1 else 1.045
    conductor_kg_km = cores * area_sqmm * cond_density * lay_factor
    metal_rate = copper_inr_per_kg if conductor == "CU" else aluminium_inr_per_kg
    conductor_cost_per_m = (conductor_kg_km / 1000.0) * metal_rate

    # 2. Geometric Diameter Buildup (mm) & Insulation Compound Weight (kg/km)
    d_cond = math.sqrt((4.0 * area_sqmm) / math.pi) * 1.12  # compacted stranded diameter
    t_ins = _nominal_insulation_thickness_mm(voltage_kv, area_sqmm, unearthed=is_unearthed)
    # Semicon screen layers for HT/EHV
    t_semi = 1.4 if voltage_kv >= 11 else 0.0
    d_core = d_cond + 2.0 * (t_ins + t_semi)

    ins_area_mm2 = cores * (math.pi / 4.0) * ((d_cond + 2.0 * t_ins) ** 2 - d_cond ** 2)
    ins_density = 1.42 if insulation == "PVC" else 0.92
    insulation_kg_km = ins_area_mm2 * ins_density * lay_factor
    ins_rate_kg = 245.0 if is_tr_xlpe else (290.0 if insulation == "XLPO" else (115.0 if insulation == "PVC" else 185.0))
    insulation_cost_per_m = (insulation_kg_km / 1000.0) * ins_rate_kg

    # Copper tape metallic screen (for >= 6.6 kV HT/EHV)
    screen_kg_km = 0.0
    if voltage_kv >= 6.6:
        # 0.1 mm copper tape with 20% overlap per core (or wire screen for EHV)
        screen_t = 0.35 if voltage_kv >= 66 else 0.12
        screen_area = cores * math.pi * d_core * screen_t * 1.2
        screen_kg_km = screen_area * 8.89
    screen_cost_per_m = (screen_kg_km / 1000.0) * copper_inr_per_kg

    # Laid-up core bundle diameter
    bundle_mult = 1.0 if cores == 1 else (2.0 if cores == 2 else (2.155 if cores == 3 else (2.414 if cores == 4 else math.sqrt(cores) * 1.18)))
    d_laid = d_core * bundle_mult

    # 3. Inner Bedding Sheath (mm)
    t_bedding = 0.6 if voltage_kv <= 1.1 else (1.0 if voltage_kv <= 33 else 1.5)
    d_bed = d_laid + 2.0 * t_bedding
    bedding_area = (math.pi / 4.0) * (d_bed ** 2 - d_laid ** 2) * (1.25 if cores > 1 else 1.0)
    bedding_kg_km = bedding_area * 1.40

    # 4. Armour Weight (kg/km)
    armour_kg_km = 0.0
    armour_rate_kg = 92.0
    d_arm = d_bed
    if armour != "UNARMOURED":
        if is_csas or armour == "CSAS":
            t_arm = 2.2
            d_arm = d_bed + 2.0 * t_arm
            armour_kg_km = (math.pi / 4.0) * (d_arm ** 2 - d_bed ** 2) * 2.703 * 1.15
            armour_rate_kg = 310.0
        elif armour == "AWA":
            t_arm = 2.0 if d_bed < 40 else 2.5
            d_arm = d_bed + 2.0 * t_arm
            armour_kg_km = math.pi * (d_bed + t_arm) * t_arm * 0.78 * 2.703 * 1.05
            armour_rate_kg = 275.0
        else:
            # Galvanised Steel Wire (GSW) or Flat Strip (GSF)
            t_arm = 0.8 if (armour == "GSF" or d_bed < 25) else (1.6 if d_bed < 45 else 2.5)
            d_arm = d_bed + 2.0 * t_arm
            fill_factor = 0.85 if armour == "GSF" else 0.76
            armour_kg_km = math.pi * (d_bed + t_arm) * t_arm * fill_factor * 7.85 * 1.04
            armour_rate_kg = 94.0
    armour_cost_per_m = (armour_kg_km / 1000.0) * armour_rate_kg

    # 5. Outer Sheath (PVC ST2 / FRLS / HDPE / LSZH)
    t_outer = max(1.4, round(0.035 * d_arm + 1.0, 2))
    d_outer = d_arm + 2.0 * t_outer
    outer_area = (math.pi / 4.0) * (d_outer ** 2 - d_arm ** 2)
    outer_density = 0.96 if ("hdpe" in text_low or voltage_kv >= 66) else 1.45
    sheath_kg_km = (outer_area * outer_density) + bedding_kg_km
    sheath_rate_kg = 195.0 if is_lszh else (155.0 if ("frls" in text_low or "hdpe" in text_low) else 118.0)
    sheath_cost_per_m = (sheath_kg_km / 1000.0) * sheath_rate_kg

    # 6. Special Construction Adders (INR/m)
    special_adder_per_m = 0.0
    if is_water_blocked:
        special_adder_per_m += 48.0 if voltage_kv >= 11 else 18.0
    if is_ofc:
        special_adder_per_m += 95.0
    if is_fire_survival:
        special_adder_per_m += max(22.0, cores * 9.5)
    if is_anti_termite:
        special_adder_per_m += max(12.0, sheath_cost_per_m * 0.14)

    raw_material_per_m = (
        conductor_cost_per_m
        + insulation_cost_per_m
        + screen_cost_per_m
        + armour_cost_per_m
        + sheath_cost_per_m
        + special_adder_per_m
    )

    # Manufacturing conversion, extrusion energy, scrap & routine test factor
    conv_pct = 0.24 if voltage_kv >= 66 else (0.18 if voltage_kv >= 11 else 0.14)
    conversion_per_m = raw_material_per_m * conv_pct
    ex_works_cost_per_m = round(raw_material_per_m + conversion_per_m, 2)
    quoted_rate_per_m = round(ex_works_cost_per_m * (1.0 + margin_pct / 100.0), 2)

    total_weight_kg_km = conductor_kg_km + insulation_kg_km + screen_kg_km + armour_kg_km + sheath_kg_km
    drum_length_m = 300 if voltage_kv >= 66 else (500 if voltage_kv >= 11 else 1000)
    drums_needed = max(1, math.ceil(length_m / drum_length_m))

    return {
        "parsed_design": {
            "voltage_kv": voltage_kv,
            "cores": cores,
            "cross_section_sqmm": area_sqmm,
            "conductor_material": conductor,
            "insulation": "TR-XLPE" if is_tr_xlpe else insulation,
            "armour_type": armour,
            "insulation_thickness_mm": t_ins,
            "approx_overall_diameter_mm": round(d_outer, 1),
            "special_features": special_features,
        },
        "bom_weights_kg_per_km": {
            "conductor_metal": round(conductor_kg_km, 1),
            "insulation_compound": round(insulation_kg_km, 1),
            "metallic_screen": round(screen_kg_km, 1),
            "armour": round(armour_kg_km, 1),
            "inner_and_outer_sheath": round(sheath_kg_km, 1),
            "total_cable_weight_kg_km": round(total_weight_kg_km, 1),
        },
        "cost_breakdown_inr_per_m": {
            "conductor_metal": round(conductor_cost_per_m, 2),
            "insulation_compound": round(insulation_cost_per_m, 2),
            "metallic_screen": round(screen_cost_per_m, 2),
            "armour": round(armour_cost_per_m, 2),
            "sheath_and_bedding": round(sheath_cost_per_m, 2),
            "special_features_adder": round(special_adder_per_m, 2),
            "manufacturing_conversion": round(conversion_per_m, 2),
            "ex_works_unit_cost": ex_works_cost_per_m,
            "quoted_unit_price": quoted_rate_per_m,
        },
        "order_summary": {
            "length_m": length_m,
            "margin_pct": margin_pct,
            "drum_length_m": drum_length_m,
            "estimated_drums": drums_needed,
            "total_weight_mt": round((total_weight_kg_km * (length_m / 1000.0)) / 1000.0, 2),
            "total_ex_works_inr": round(ex_works_cost_per_m * length_m, 2),
            "total_quoted_ex_gst_inr": round(quoted_rate_per_m * length_m, 2),
            "total_quoted_incl_gst_inr": round(quoted_rate_per_m * length_m * 1.18, 2),
        },
    }


# ── 3. Reverse Auction (RA) Floor-Price & Live L1 Simulator ──────────────────

def simulate_reverse_auction(
    quote: dict[str, Any],
    min_margin_pct: float = 4.0,
    competitor_l1_incl_gst: Optional[float] = None,
    decrement_pct: float = 0.5,
    rounds: int = 6,
) -> dict[str, Any]:
    """
    Calculate the commercial walk-away floor price, margin headroom, live L1
    beat/walk-away recommendation, and round-by-round Reverse Auction bid ladder.
    """
    base_total = float(quote.get("base_total", 0.0))
    freight = float(quote.get("freight_cost", 0.0))
    finance = float(quote.get("finance_cost", 0.0))
    gst_rate = float(quote.get("gst_rate_pct", 18.0)) / 100.0

    current_ex_gst = float(quote.get("final_total_price", base_total))
    current_incl_gst = float(quote.get("grand_total_incl_gst", current_ex_gst * (1.0 + gst_rate)))

    hard_cost_ex_gst = round(base_total + freight + finance, 2)
    hard_cost_incl_gst = round(hard_cost_ex_gst * (1.0 + gst_rate), 2)

    walk_away_ex_gst = round(hard_cost_ex_gst * (1.0 + min_margin_pct / 100.0), 2)
    walk_away_incl_gst = round(walk_away_ex_gst * (1.0 + gst_rate), 2)

    headroom_incl_gst = round(max(0.0, current_incl_gst - walk_away_incl_gst), 2)
    headroom_pct = round((headroom_incl_gst / current_incl_gst * 100.0), 2) if current_incl_gst > 0 else 0.0

    # Evaluate Live Competitor L1 Price if entered
    l1_analysis: Optional[dict[str, Any]] = None
    if competitor_l1_incl_gst is not None and competitor_l1_incl_gst > 0:
        proposed_bid_incl_gst = round(competitor_l1_incl_gst * (1.0 - decrement_pct / 100.0), 2)
        proposed_ex_gst = round(proposed_bid_incl_gst / (1.0 + gst_rate), 2)
        net_profit = round(proposed_ex_gst - hard_cost_ex_gst, 2)
        net_margin_pct = round((net_profit / hard_cost_ex_gst) * 100.0, 2) if hard_cost_ex_gst > 0 else 0.0

        if net_margin_pct < min_margin_pct:
            verdict = "WALK_AWAY_LOSS"
            recommendation = (
                f"DO NOT BID below ₹{walk_away_incl_gst:,.2f}. Beating L1 at ₹{proposed_bid_incl_gst:,.2f} "
                f"leaves {net_margin_pct:.2f}% margin (below your {min_margin_pct:.1f}% board floor)."
            )
        elif net_margin_pct < (min_margin_pct + 2.5):
            verdict = "THIN_MARGIN_WARN"
            recommendation = (
                f"Caution: Beating L1 at ₹{proposed_bid_incl_gst:,.2f} yields thin {net_margin_pct:.2f}% "
                f"net margin (₹{net_profit:,.2f} profit). Require Commercial Director sign-off."
            )
        else:
            verdict = "SAFE_TO_BID"
            recommendation = (
                f"Safe to counter-bid ₹{proposed_bid_incl_gst:,.2f} (L1 -{decrement_pct}%): "
                f"retains {net_margin_pct:.2f}% net margin (₹{net_profit:,.2f} profit above hard cost)."
            )

        l1_analysis = {
            "competitor_l1_incl_gst": round(competitor_l1_incl_gst, 2),
            "proposed_bid_incl_gst": proposed_bid_incl_gst,
            "proposed_bid_ex_gst": proposed_ex_gst,
            "net_profit_inr": net_profit,
            "net_margin_pct": net_margin_pct,
            "verdict": verdict,
            "recommendation": recommendation,
        }

    # Generate Round-by-Round Decrement Ladder from current bid down to walk-away floor
    ladder: list[dict[str, Any]] = []
    step_pct = max(0.5, decrement_pct * 2.0)
    price = current_incl_gst
    for r in range(1, max(1, min(rounds, 12)) + 1):
        price = round(price * (1.0 - step_pct / 100.0), 2)
        if price < walk_away_incl_gst:
            price = walk_away_incl_gst
        ex_g = round(price / (1.0 + gst_rate), 2)
        profit = round(ex_g - hard_cost_ex_gst, 2)
        m_pct = round((profit / hard_cost_ex_gst) * 100.0, 2) if hard_cost_ex_gst > 0 else 0.0
        ladder.append({
            "round": r,
            "bid_incl_gst": price,
            "bid_ex_gst": ex_g,
            "net_margin_pct": m_pct,
            "net_profit_inr": profit,
            "status": "FLOOR_REACHED" if price <= walk_away_incl_gst + 1 else ("THIN" if m_pct < min_margin_pct + 2.5 else "HEALTHY"),
        })
        if price <= walk_away_incl_gst:
            break

    return {
        "current_bid_ex_gst": round(current_ex_gst, 2),
        "current_bid_incl_gst": round(current_incl_gst, 2),
        "hard_cost_ex_gst": hard_cost_ex_gst,
        "hard_cost_incl_gst": hard_cost_incl_gst,
        "min_margin_pct": min_margin_pct,
        "walk_away_floor_ex_gst": walk_away_ex_gst,
        "walk_away_floor_incl_gst": walk_away_incl_gst,
        "ra_headroom_incl_gst": headroom_incl_gst,
        "ra_headroom_pct": headroom_pct,
        "l1_analysis": l1_analysis,
        "decrement_ladder": ladder,
    }


# ── 4. GePNIC / Utility Excel BOQ Template Filler (Formula-Preserving) ───────

def _desc_similarity(a: str, b: str) -> float:
    ta = set(re.findall(r"[a-z0-9.]+", a.lower()))
    tb = set(re.findall(r"[a-z0-9.]+", b.lower()))
    if not ta or not tb:
        return 0.0
    inter = len(ta & tb)
    return inter / max(1, min(len(ta), len(tb)))


def fill_boq_excel_template(
    template_bytes: bytes,
    quote: dict[str, Any],
) -> tuple[bytes, dict[str, Any]]:
    """
    Fill an official GePNIC / PSU Excel BOQ template (.xlsx) with our job's quoted
    unit rates while strictly preserving all formulas, merged cells, and formatting.
    """
    wb = openpyxl.load_workbook(io.BytesIO(template_bytes), data_only=False)
    line_items = quote.get("line_items") or []
    gst_rate = float(quote.get("gst_rate_pct", 18.0))
    green_fill = PatternFill(start_color="E8F5E9", end_color="E8F5E9", fill_type="solid")

    filled_rows: list[dict[str, Any]] = []
    skipped_formulas = 0
    unmatched_rows = 0

    for ws in wb.worksheets:
        header_row_idx = None
        col_line = None
        col_desc = None
        col_rate = None
        col_gst = None

        # Detect header row within first 25 rows
        for r_idx in range(1, min(26, ws.max_row + 1)):
            vals = [str(ws.cell(r_idx, c).value or "").strip().lower() for c in range(1, min(25, ws.max_column + 1))]
            joined = " ".join(vals)
            if any(k in joined for k in ("description", "item", "particulars")) and any(
                k in joined for k in ("rate", "price", "basic", "unit cost")
            ):
                header_row_idx = r_idx
                for c_idx, txt in enumerate(vals, start=1):
                    if col_line is None and any(k in txt for k in ("sl", "sr", "s.no", "item no", "line")):
                        col_line = c_idx
                    if col_desc is None and any(k in txt for k in ("description", "particulars", "specification", "item")):
                        if "no" not in txt:
                            col_desc = c_idx
                    if col_rate is None and any(k in txt for k in ("basic rate", "unit rate", "rate in figures", "quoted rate", "rate", "unit price")):
                        if "total" not in txt and "amount" not in txt and "gst" not in txt and "word" not in txt:
                            col_rate = c_idx
                    if col_gst is None and "gst" in txt and ("%" in txt or "rate" in txt):
                        col_gst = c_idx
                break

        if not header_row_idx or not col_desc or not col_rate:
            continue

        # Iterate data rows below header
        for r_idx in range(header_row_idx + 1, ws.max_row + 1):
            desc_val = str(ws.cell(r_idx, col_desc).value or "").strip()
            line_val = str(ws.cell(r_idx, col_line).value or "").strip() if col_line else ""
            if not desc_val or len(desc_val) < 6:
                continue
            if any(k in desc_val.lower() for k in ("total", "grand total", "sub-total", "subtotal")):
                continue

            # Find best matching priced line_item
            best_item = None
            best_score = 0.0
            for it in line_items:
                it_line = str(it.get("line_no") or "").strip()
                it_desc = f"{it.get('rfp_item_name', '')} {it.get('description', '')}"
                sim = _desc_similarity(desc_val, it_desc)
                if line_val and it_line and line_val.rstrip(".") == it_line.rstrip("."):
                    sim = max(sim + 0.35, 0.55 if sim >= 0.15 else sim)
                if sim > best_score:
                    best_score = sim
                    best_item = it

            if not best_item or best_score < 0.25:
                unmatched_rows += 1
                continue

            rate_cell = ws.cell(r_idx, col_rate)
            # Never overwrite an existing Excel formula!
            if isinstance(rate_cell.value, str) and rate_cell.value.strip().startswith("="):
                skipped_formulas += 1
                continue

            quoted_rate = round(float(best_item.get("quoted_unit_price", best_item.get("unit_price", 0.0))), 2)
            rate_cell.value = quoted_rate
            rate_cell.fill = green_fill

            if col_gst:
                gst_cell = ws.cell(r_idx, col_gst)
                if not (isinstance(gst_cell.value, str) and gst_cell.value.strip().startswith("=")):
                    gst_cell.value = gst_rate
                    gst_cell.fill = green_fill

            filled_rows.append({
                "sheet": ws.title,
                "excel_row": r_idx,
                "template_item": desc_val[:90],
                "matched_sku": best_item.get("sku_id", ""),
                "filled_unit_rate": quoted_rate,
                "match_score": round(min(1.0, best_score), 2),
            })

    out_buf = io.BytesIO()
    wb.save(out_buf)
    return out_buf.getvalue(), {
        "rows_filled": len(filled_rows),
        "unmatched_rows": unmatched_rows,
        "formulas_preserved": skipped_formulas,
        "details": filled_rows,
    }
