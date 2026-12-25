# src/spec_engine.py — Parametric Cable Spec Decoder, Constraint Solver & GTP Deviation Engine
import math
import re
from typing import Any

from rank_bm25 import BM25Okapi

AWG_TO_SQMM: dict[str, float] = {
    "26": 0.129,
    "24": 0.205,
    "23": 0.258,
    "22": 0.326,
    "20": 0.518,
    "18": 0.823,
    "16": 1.31,
    "14": 2.08,
    "12": 3.31,
    "10": 5.26,
    "8":  8.37,
    "6":  13.3,
    "4":  21.2,
    "2":  33.6,
    "1/0": 53.5,
    "2/0": 67.4,
    "4/0": 107.2,
}

# Fire-performance hierarchy: higher rank can satisfy lower requirement
INSULATION_RANK = {
    "PVC": 1,
    "FR_PVC": 2,
    "FRLS_PVC": 3,
    "LSZH": 4,
    "XLPE": 5,
    "PE": 5,
    "XLPO": 6,
    "PTFE": 7,
}


def parse_cable_requirement(text: str) -> dict[str, Any]:
    """
    Deterministically parse an RFP cable description into canonical engineering parameters,
    including Indian IS 7098 / IS 1554 shorthand codes (A2XWY, A2XFY, 2XWY, A2XWaY),
    AWG-to-sq.mm conversion, voltage grade normalization, and core/pair formation.
    """
    raw = text or ""
    lower = raw.lower()

    spec: dict[str, Any] = {
        "raw_description": raw.strip(),
        "voltage_kv": None,
        "conductor_material": None,   # CU | AL | TINNED_CU | SPC
        "formation_type": "CORE",     # CORE | PAIR
        "cores": None,
        "cross_section_sqmm": None,
        "insulation": None,
        "armour_required": None,      # True | False | None
        "armour_type": None,
        "sheath_type": None,
        "screening": None,
        "product_family": None,
    }

    # 1. Indian Cable Designation Code Decoder (e.g. A2XFY, A2XWY, A2XWaY, 2XWY, 2XFY)
    code_m = re.search(r"\b(A?)(2X|Y)(Wa|W|F)?(Y|FR|FRLS)\b", raw)
    if code_m:
        al_flag, ins_code, arm_code, _ = code_m.groups()
        spec["conductor_material"] = "AL" if al_flag == "A" else "CU"
        spec["insulation"] = "XLPE" if ins_code == "2X" else "PVC"
        if arm_code:
            spec["armour_required"] = True
            spec["armour_type"] = {"Wa": "AWA", "W": "GSW", "F": "GSF"}[arm_code]

    # 2. Voltage Grade Normalization (kV)
    kv_slash = re.search(r"(\d+(?:\.\d+)?)\s*/\s*(\d+(?:\.\d+)?)\s*(kv|v)\b", lower)
    if kv_slash:
        u_val = float(kv_slash.group(2))
        unit = kv_slash.group(3)
        spec["voltage_kv"] = round(u_val / 1000.0, 3) if unit == "v" else u_val
    else:
        kv_m = re.search(r"\b(\d+(?:\.\d+)?)\s*kv\b", lower)
        if kv_m:
            spec["voltage_kv"] = float(kv_m.group(1))
        else:
            v_m = re.search(r"\b(1100|600|750|500|450|300)\s*v(?:olts?|grade)?\b", lower)
            if v_m:
                v_num = float(v_m.group(1))
                spec["voltage_kv"] = 1.1 if v_num >= 1000 else round(v_num / 1000.0, 2)

    # 3. Product Family & Special Categories
    if any(k in lower for k in ("cat6", "cat 6", "cat5", "lan cable", "ethernet")):
        spec["product_family"] = "DATA_LAN"
        spec["formation_type"] = "PAIR"
        spec["cores"] = 4
    elif any(k in lower for k in ("solar", "pv cable", "en 50618", "xlpo")):
        spec["product_family"] = "SOLAR_DC"
    elif any(k in lower for k in ("ptfe", "hook-up", "hook up", "silver plated", "mil-w", "jss 51034")):
        spec["product_family"] = "SPECIALTY"
    elif "pair" in lower or "triad" in lower or "instrumentation" in lower:
        spec["product_family"] = "INSTRUMENTATION"
        spec["formation_type"] = "PAIR"

    # 4. Formation (Cores / Pairs) & Cross-Sectional Area (sq.mm / AWG)
    # Match patterns like "3C x 400 sq.mm", "3.5 Core x 240 sqmm", "12 Pair x 0.5 sq.mm", "1x4mm"
    combo_m = re.search(
        r"\b(\d+(?:\.5)?)\s*(c|core|cores|p|pair|pairs)\s*[x×,\s]+\s*(\d+(?:\.\d+)?)\s*(?:sq\.?\s*mm|sqmm|mm2|mm²|mm)?\b",
        lower,
    )
    if combo_m:
        c_val = float(combo_m.group(1))
        f_unit = combo_m.group(2)
        s_val = float(combo_m.group(3))
        spec["cores"] = 4 if c_val == 3.5 else int(c_val)
        spec["formation_type"] = "PAIR" if f_unit.startswith("p") else "CORE"
        if 0.1 <= s_val <= 2500:
            spec["cross_section_sqmm"] = s_val
    else:
        # Separate core/pair and size regexes
        if "single core" in lower or re.search(r"\b1\s*c(?:ore)?\b", lower):
            spec["cores"] = 1
        else:
            cm = re.search(r"\b(\d+(?:\.5)?)\s*(cores?|pairs?)\b", lower)
            if cm:
                c_val = float(cm.group(1))
                spec["cores"] = 4 if c_val == 3.5 else int(c_val)
                if "pair" in cm.group(2):
                    spec["formation_type"] = "PAIR"
            else:
                xm = re.search(r"\b(\d+)\s*[x×]\s*(\d+(?:\.\d+)?)\s*(?:sq\.?\s*mm|sqmm|mm)\b", lower)
                if xm:
                    spec["cores"] = int(xm.group(1))
                    spec["cross_section_sqmm"] = float(xm.group(2))

        if spec["cross_section_sqmm"] is None:
            sm = re.search(r"\b(\d+(?:\.\d+)?)\s*(?:sq\.?\s*mm|sqmm|mm2|mm²)\b", lower)
            if sm:
                spec["cross_section_sqmm"] = float(sm.group(1))

    # AWG check
    awg_m = re.search(r"\b(\d+/\d+|\d+)\s*awg\b", lower)
    if awg_m:
        awg_key = awg_m.group(1)
        if awg_key in AWG_TO_SQMM:
            spec["cross_section_sqmm"] = AWG_TO_SQMM[awg_key]

    # 5. Conductor Metal
    if "silver plated" in lower or re.search(r"\bspc\b", lower):
        spec["conductor_material"] = "SPC"
    elif "tinned copper" in lower or re.search(r"\batc\b", lower):
        spec["conductor_material"] = "TINNED_CU"
    elif "copper" in lower or "plain annealed" in lower or re.search(r"\bcu\b", lower):
        spec["conductor_material"] = "CU"
    elif "aluminium" in lower or "aluminum" in lower or re.search(r"\bal\b", lower):
        spec["conductor_material"] = "AL"

    # 6. Insulation
    if "ptfe" in lower or "teflon" in lower:
        spec["insulation"] = "PTFE"
    elif "xlpo" in lower:
        spec["insulation"] = "XLPO"
    elif "xlpe" in lower or "cross linked" in lower or "is 7098" in lower or "is:7098" in lower:
        spec["insulation"] = "XLPE"
    elif any(k in lower for k in ("lszh", "zhfr", "halogen free", "lshf")):
        spec["insulation"] = "LSZH"
    elif "frls" in lower:
        spec["insulation"] = "FRLS_PVC"
    elif re.search(r"\b(fr pvc|flame retardant|fr-pvc)\b", lower):
        spec["insulation"] = "FR_PVC"
    elif re.search(r"\b(pe insulated|polyethylene|hdpe insulated)\b", lower):
        spec["insulation"] = "PE"
    elif "pvc" in lower:
        spec["insulation"] = "PVC"

    # 7. Armouring
    if "unarmoured" in lower or "unarmored" in lower or "unsheathed" in lower:
        spec["armour_required"] = False
    elif any(k in lower for k in ("armoured", "armored", "swa", "awa", "eccs", "steel strip", "steel wire")):
        spec["armour_required"] = True
        if "eccs" in lower:
            spec["armour_type"] = "ECCS"
        elif "awa" in lower or "aluminium wire armour" in lower:
            spec["armour_type"] = "AWA"
        elif "strip" in lower or "gsf" in lower:
            spec["armour_type"] = "GSF"
        elif "swa" in lower or "steel wire" in lower:
            spec["armour_type"] = "GSW"

    # 8. Screening & Outer Sheath
    if "individual" in lower and "overall" in lower:
        spec["screening"] = "IND_OVERALL_AL_MYLAR"
    elif "overall screen" in lower or "overall shield" in lower:
        spec["screening"] = "OVERALL_AL_MYLAR"
    elif "stp" in lower or "ftp" in lower:
        spec["screening"] = "STP"

    if "hdpe" in lower and "sheath" in lower:
        spec["sheath_type"] = "HDPE"
    elif "frls" in lower:
        spec["sheath_type"] = "FRLS"

    # Infer product family if unset
    if not spec["product_family"]:
        v = spec["voltage_kv"] or 1.1
        c = spec["cores"] or 1
        if v >= 66.0:
            spec["product_family"] = "EHV_POWER"
        elif v >= 6.0:
            spec["product_family"] = "HT_POWER"
        elif c >= 6 and (spec["cross_section_sqmm"] or 2.5) <= 4.0:
            spec["product_family"] = "CONTROL"
        elif "flexible" in lower and c >= 2:
            spec["product_family"] = "FLEXIBLE_MULTICORE"
        elif spec["armour_required"] or (spec["cross_section_sqmm"] or 0) >= 25:
            spec["product_family"] = "LT_POWER"
        else:
            spec["product_family"] = "HOUSE_WIRE"

    return spec


def _metal_compatible(req_metal: str | None, sku_metal: str) -> tuple[bool, str]:
    if not req_metal:
        return True, "COMPLIANT"
    if req_metal == sku_metal:
        return True, "COMPLIANT"
    # Tinned Cu and Plain Cu are close copper variants (minor deviation, not Cu-vs-Al knock-out)
    if {req_metal, sku_metal} <= {"CU", "TINNED_CU", "SPC"}:
        return True, "MINOR_DEVIATION"
    return False, "HARD_DEVIATION"


def score_sku_against_spec(
    req: dict[str, Any],
    sku: dict[str, Any],
    bm25_norm: float = 0.0,
    datasheet_context: str = "",
    item_gtp_context: str = "",
) -> dict[str, Any]:
    """
    Evaluate a catalog SKU against a parsed CableRequirementSpec using electrical
    engineering constraints, producing a calibrated confidence score (0-98) and
    an attribute-by-attribute GTP Compliance & Deviation Matrix.
    """
    score = 94.0
    hard_violations: list[str] = []
    soft_deviations: list[str] = []
    matrix: list[dict[str, str]] = []

    # 1. Formation Type (CORE vs PAIR) — Hard constraint
    req_form = req.get("formation_type") or "CORE"
    sku_form = sku.get("formation_type") or "CORE"
    if req_form != sku_form:
        hard_violations.append(f"Formation mismatch: required {req_form}, SKU is {sku_form}")
        score -= 45
        matrix.append({"parameter": "Formation", "required": req_form, "offered": sku_form, "status": "HARD_DEVIATION"})

    # 2. Voltage Grade (kV) — Never down-rate voltage!
    req_v = req.get("voltage_kv")
    sku_v = float(sku.get("voltage_kv") or 1.1)
    if req_v is not None:
        if sku_v + 0.05 < req_v:
            hard_violations.append(f"Voltage down-rated: SKU {sku_v}kV < required {req_v}kV")
            score -= 50
            matrix.append({"parameter": "Voltage Grade", "required": f"{req_v} kV", "offered": f"{sku_v} kV", "status": "HARD_DEVIATION"})
        elif sku_v > req_v * 2.2 and req_v >= 1.0:
            soft_deviations.append(f"Over-rated voltage class: {sku_v}kV offered for {req_v}kV")
            score -= 22
            matrix.append({"parameter": "Voltage Grade", "required": f"{req_v} kV", "offered": f"{sku_v} kV", "status": "MINOR_DEVIATION"})
        else:
            status = "SUPERIOR" if sku_v > req_v + 0.1 else "COMPLIANT"
            matrix.append({"parameter": "Voltage Grade", "required": f"{req_v} kV", "offered": f"{sku_v} kV", "status": status})

    # 3. Core / Pair Count
    req_c = req.get("cores")
    sku_c = int(sku.get("cores") or 1)
    if req_c is not None:
        if sku_c < req_c:
            hard_violations.append(f"Insufficient {req_form.lower()} count: SKU {sku_c} < required {req_c}")
            score -= 40
            matrix.append({"parameter": f"{req_form.title()} Count", "required": str(req_c), "offered": str(sku_c), "status": "HARD_DEVIATION"})
        elif sku_c > req_c:
            soft_deviations.append(f"Higher {req_form.lower()} count offered: {sku_c} vs {req_c}")
            score -= min(25, (sku_c - req_c) * 6)
            matrix.append({"parameter": f"{req_form.title()} Count", "required": str(req_c), "offered": str(sku_c), "status": "MINOR_DEVIATION"})
        else:
            matrix.append({"parameter": f"{req_form.title()} Count", "required": str(req_c), "offered": str(sku_c), "status": "COMPLIANT"})

    # 4. Conductor Cross-Section (sq.mm) — CRITICAL: never allow undersized power cable!
    req_s = req.get("cross_section_sqmm")
    sku_s = float(sku.get("cross_section_sqmm") or 0)
    if req_s is not None and sku_s > 0:
        rel_diff = (sku_s - req_s) / max(req_s, 0.05)
        if abs(rel_diff) <= 0.06:
            matrix.append({"parameter": "Cross Section", "required": f"{req_s:g} sq.mm", "offered": f"{sku_s:g} sq.mm", "status": "COMPLIANT"})
        elif sku_s < req_s:
            # For Cat6 24AWG vs 23AWG or minor instrumentation gauge mismatch (<25%), treat as minor deviation requiring HITL (<75%);
            # for power cables or >25% undersizing (like 400 sqmm for 1000 sqmm!), hard violation!
            if req.get("product_family") in ("DATA_LAN", "INSTRUMENTATION") and rel_diff >= -0.35:
                soft_deviations.append(f"Conductor gauge deviation: SKU {sku_s:g} sq.mm vs required {req_s:g} sq.mm")
                score -= 24
                matrix.append({"parameter": "Cross Section", "required": f"{req_s:g} sq.mm", "offered": f"{sku_s:g} sq.mm", "status": "MINOR_DEVIATION"})
            else:
                hard_violations.append(
                    f"Undersized conductor hazard: SKU {sku_s:g} sq.mm < required {req_s:g} sq.mm"
                )
                score -= 55
                matrix.append({"parameter": "Cross Section", "required": f"{req_s:g} sq.mm", "offered": f"{sku_s:g} sq.mm", "status": "HARD_DEVIATION"})
        else:
            # Upsized conductor (electrically safe, higher cost / gland diameter deviation)
            penalty = min(28.0, math.log2(sku_s / req_s) * 16.0)
            soft_deviations.append(f"Upsized conductor offered: {sku_s:g} sq.mm for {req_s:g} sq.mm")
            score -= penalty
            matrix.append({"parameter": "Cross Section", "required": f"{req_s:g} sq.mm", "offered": f"{sku_s:g} sq.mm", "status": "SUPERIOR"})

    # 5. Conductor Metal (Copper vs Aluminium)
    req_m = req.get("conductor_material")
    sku_m = str(sku.get("conductor_material") or "CU")
    m_ok, m_status = _metal_compatible(req_m, sku_m)
    if req_m:
        if not m_ok:
            hard_violations.append(f"Conductor metal mismatch: SKU is {sku_m}, tender requires {req_m}")
            score -= 45
        elif m_status == "MINOR_DEVIATION":
            soft_deviations.append(f"Conductor plating variant: {sku_m} offered for {req_m}")
            score -= 10
        matrix.append({"parameter": "Conductor Metal", "required": req_m, "offered": sku_m, "status": m_status})

    # 6. Insulation Material
    req_ins = req.get("insulation")
    sku_ins = str(sku.get("insulation") or "PVC")
    if req_ins:
        if req_ins == sku_ins:
            matrix.append({"parameter": "Insulation", "required": req_ins, "offered": sku_ins, "status": "COMPLIANT"})
        elif INSULATION_RANK.get(sku_ins, 1) > INSULATION_RANK.get(req_ins, 1) and req_ins in ("PVC", "FR_PVC", "FRLS_PVC"):
            matrix.append({"parameter": "Insulation", "required": req_ins, "offered": sku_ins, "status": "SUPERIOR"})
            score -= 3
        else:
            soft_deviations.append(f"Insulation deviation: SKU {sku_ins} vs required {req_ins}")
            score -= 22
            matrix.append({"parameter": "Insulation", "required": req_ins, "offered": sku_ins, "status": "MINOR_DEVIATION"})

    # 7. Armouring & Single-Core AC Magnetic Eddy-Current Physics Rule
    req_arm = req.get("armour_required")
    sku_arm = str(sku.get("armour_type") or "UNARMOURED")
    sku_is_armoured = sku_arm != "UNARMOURED"

    if req_arm is True and not sku_is_armoured:
        hard_violations.append("Unarmoured SKU cannot satisfy mandatory Armoured cable requirement")
        score -= 40
        matrix.append({"parameter": "Armouring", "required": req.get("armour_type") or "ARMOURED", "offered": "UNARMOURED", "status": "HARD_DEVIATION"})
    elif req_arm is False and sku_is_armoured:
        soft_deviations.append(f"Armoured cable ({sku_arm}) offered for unarmoured requirement")
        score -= 18
        matrix.append({"parameter": "Armouring", "required": "UNARMOURED", "offered": sku_arm, "status": "MINOR_DEVIATION"})
    elif req_arm is True and sku_is_armoured:
        # Physics check: 1-Core AC armoured cable MUST NOT use magnetic steel (GSW/GSF)
        if sku_c == 1 and req.get("product_family") != "SOLAR_DC" and sku_arm in ("GSW", "GSF"):
            hard_violations.append("Single-core AC cable cannot use magnetic steel armour (eddy-current heating hazard)")
            score -= 45
            matrix.append({"parameter": "Armouring", "required": "Non-Magnetic AWA", "offered": sku_arm, "status": "HARD_DEVIATION"})
        elif req.get("armour_type") and req["armour_type"] != sku_arm:
            soft_deviations.append(f"Armour construction variant: {sku_arm} vs {req['armour_type']}")
            score -= 10
            matrix.append({"parameter": "Armouring", "required": req["armour_type"], "offered": sku_arm, "status": "MINOR_DEVIATION"})
        else:
            matrix.append({"parameter": "Armouring", "required": req.get("armour_type") or "ARMOURED", "offered": sku_arm, "status": "COMPLIANT"})

    # 8. Screening & Outer Sheath checks
    if req.get("screening") and req["screening"] != sku.get("screening"):
        soft_deviations.append(f"Screen deviation: {sku.get('screening')} vs {req['screening']}")
        score -= 12
        matrix.append({"parameter": "Screening", "required": req["screening"], "offered": str(sku.get("screening")), "status": "MINOR_DEVIATION"})

    if req.get("sheath_type") and req["sheath_type"] != sku.get("sheath_type"):
        soft_deviations.append(f"Outer sheath variant: {sku.get('sheath_type')} vs {req['sheath_type']}")
        score -= 8
        matrix.append({"parameter": "Outer Sheath", "required": req["sheath_type"], "offered": str(sku.get("sheath_type")), "status": "MINOR_DEVIATION"})

    # 9. Hidden Semantic GTP Clauses & Datasheet Evidence Verification
    from src.verification_engine import evaluate_semantic_gtp_clauses

    sem = evaluate_semantic_gtp_clauses(
        item_desc=str(req.get("raw_description") or ""),
        sku_row=sku,
        datasheet_context=datasheet_context,
        item_gtp_context=item_gtp_context,
    )
    matrix.extend(sem["matrix_rows"])
    hard_violations.extend(sem["semantic_hard_fails"])
    unverified_clauses = sem["unverified_clauses"]

    # Lexical BM25 tie-breaker boost (+0 to +4 pts)
    score += bm25_norm * 4.0

    # Guardrail: if the description had ZERO parseable engineering ratings (voltage/cores/size/metal),
    # never award high confidence — flag for engineering review!
    parsed_spec_count = sum(
        1
        for k in ("voltage_kv", "cores", "cross_section_sqmm", "conductor_material", "insulation")
        if req.get(k) is not None
    )

    # Enforce strict engineering confidence ceiling
    if parsed_spec_count == 0:
        final_conf = min(35, max(15, int(round(20 + bm25_norm * 15))))
        disposition = "MAKE_TO_ORDER_OR_REVIEW"
    elif hard_violations:
        final_conf = max(15, min(55, int(round(score - 25))))
        disposition = "MAKE_TO_ORDER_OR_REVIEW"
    elif unverified_clauses:
        # Never claim 90%+ compliance when a mandated GTP feature lacks datasheet proof!
        final_conf = min(68, max(58, int(round(score - 22))))
        disposition = "UNVERIFIED_DATASHEET_CLAUSE"
    elif soft_deviations:
        final_conf = max(58, min(82, int(round(score))))
        disposition = "MATCH_WITH_DEVIATION" if final_conf < 75 else "STANDARD_MATCH"
    else:
        final_conf = max(86, min(98, int(round(score))))
        disposition = "STANDARD_MATCH"

    return {
        "sku_id": sku["sku_id"],
        "description": sku["description"],
        "unit_price": sku["unit_price"],
        "confidence": final_conf,
        "disposition": disposition,
        "hard_violations": hard_violations,
        "soft_deviations": soft_deviations,
        "unverified_clauses": unverified_clauses,
        "compliance_matrix": matrix,
    }


def rank_candidates_for_item(
    item_desc: str, catalog_rows: list[dict[str, Any]], top_k: int = 5
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """
    Combine BM25 lexical scoring with deterministic parametric constraint evaluation
    across the entire PIM catalog to return (parsed_req_spec, top_k_scored_candidates).
    """
    req_spec = parse_cable_requirement(item_desc)
    if not catalog_rows:
        return req_spec, []

    corpus = [
        re.findall(
            r"[a-z0-9.]+",
            f"{r['sku_id']} {r['description']} {r.get('product_family', '')} {r.get('standard_code', '')}".lower(),
        )
        for r in catalog_rows
    ]
    bm25 = BM25Okapi(corpus)
    q_tokens = re.findall(r"[a-z0-9.]+", item_desc.lower())
    raw_bm25 = bm25.get_scores(q_tokens)
    max_b = max(raw_bm25) if len(raw_bm25) > 0 and max(raw_bm25) > 0 else 1.0

    scored = []
    for idx, row in enumerate(catalog_rows):
        b_norm = float(raw_bm25[idx]) / float(max_b)
        ev = score_sku_against_spec(req_spec, row, bm25_norm=b_norm)
        ev["_sort_key"] = (
            1 if not ev["hard_violations"] else 0,
            ev["confidence"],
            b_norm,
        )
        scored.append(ev)

    scored.sort(key=lambda x: x["_sort_key"], reverse=True)
    for s in scored:
        s.pop("_sort_key", None)

    return req_spec, scored[:top_k]
