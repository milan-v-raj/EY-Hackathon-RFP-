# src/pricing_agent.py — Interactive Commercial BOM, Per-Line Margin, LME Metal, Freight & Finance Engine
import logging
import math
import os
from typing import Any, Optional

from src.config import (
    DEFAULT_SERVICE_FEE,
    GST_RATE,
    LME_ALUMINIUM_INR_PER_KG,
    LME_COPPER_INR_PER_KG,
    MARGIN_MULTIPLIER,
    PRICING_DB_PATH,
)
from src.db import get_company_profile, get_sku_by_id, list_services
from src.document_parser import normalize_quantity_and_unit
from src.spec_engine import parse_cable_requirement

logger = logging.getLogger(__name__)

_BASELINE_CU_INR_KG = 845.0
_BASELINE_AL_INR_KG = 235.0


class PricingAgent:
    """
    Deterministic Commercial Estimator supporting:
      1. Primary-key SQLite/Postgres PIM SKU lookup (zero LLM SKU drift).
      2. Live LME / IEEMA Copper & Aluminium metal-weight price adjustment.
      3. Per-line Margin %, Discount %, Quantity & Unit-Rate commercial overrides.
      4. FOR Freight & Transit Insurance, Working Capital Credit-Days Cost,
         and EMD / Performance Bank Guarantee (PBG) Finance Charges.
      5. Standard cable drum calculation, phrase-triggered testing fees, and 18% GST (HSN 8544).
    """

    def __init__(self, db_path: str = PRICING_DB_PATH):
        self.db_path = db_path
        self.default_cu = float(os.environ.get("LME_COPPER_INR_PER_KG", LME_COPPER_INR_PER_KG))
        self.default_al = float(os.environ.get("LME_ALUMINIUM_INR_PER_KG", LME_ALUMINIUM_INR_PER_KG))

    def _adjust_price_for_metal_index(
        self, sku_row: dict[str, Any], cu_rate: float, al_rate: float
    ) -> float:
        base_price = float(sku_row.get("unit_price") or 0.0)
        metal_wt_per_m = float(sku_row.get("metal_wt_kg_per_km") or 0.0) / 1000.0
        metal = str(sku_row.get("conductor_material") or "CU").upper()

        if metal in ("CU", "TINNED_CU", "SPC"):
            delta = (cu_rate - _BASELINE_CU_INR_KG) * metal_wt_per_m
        elif metal == "AL":
            delta = (al_rate - _BASELINE_AL_INR_KG) * metal_wt_per_m
        else:
            delta = 0.0

        return round(max(1.0, base_price + delta), 2)

    def _estimate_mto_price(
        self, item_desc: str, cu_rate: float, al_rate: float
    ) -> tuple[str, float, str]:
        spec = parse_cable_requirement(item_desc)
        cores = int(spec.get("cores") or 1)
        sqmm = float(spec.get("cross_section_sqmm") or 16.0)
        metal = spec.get("conductor_material") or "CU"
        voltage = float(spec.get("voltage_kv") or 1.1)

        density = 2.72 if metal == "AL" else 8.89
        metal_kg_per_m = (cores * sqmm * density * 1.03) / 1000.0
        metal_rate = al_rate if metal == "AL" else cu_rate
        metal_cost = metal_kg_per_m * metal_rate

        if voltage >= 66.0:
            insulation_factor = 1.85
        elif voltage >= 33.0:
            insulation_factor = 1.65
        elif voltage >= 11.0:
            insulation_factor = 1.48
        else:
            insulation_factor = 1.32

        unit_price = round(max(45.0, metal_cost * insulation_factor), 2)
        hsn = "854460" if voltage > 1.1 else "854449"
        label = f"MTO Custom Design: {voltage:g}kV {cores}x{sqmm:g} sq.mm ({metal})"
        return label, unit_price, hsn

    def _calculate_service_costs(
        self, testing_reqs: str, total_drums: int, max_voltage_kv: float
    ) -> tuple[float, list[dict[str, Any]]]:
        text_lower = (testing_reqs or "").lower()
        all_services = list_services()
        matched: list[dict[str, Any]] = []

        for svc in all_services:
            phrases = [
                p.strip().lower()
                for p in str(svc.get("trigger_phrases") or "").split(",")
                if p.strip()
            ]
            if not phrases:
                continue
            if any(ph in text_lower for ph in phrases):
                cost = float(svc["cost"])
                basis = svc.get("billing_basis", "FLAT")
                qty = 1
                if basis == "PER_DRUM" and total_drums > 0:
                    qty = total_drums
                    cost = cost * qty
                matched.append({
                    "service_id": svc["service_id"],
                    "description": svc["description"],
                    "category": svc.get("category", "ACCEPTANCE_TEST"),
                    "quantity": qty,
                    "unit_cost": float(svc["cost"]),
                    "total_cost": round(cost, 2),
                })

        has_drum_pkg = any(m["service_id"].startswith("PKG_DRUM") for m in matched)
        if total_drums > 0 and not has_drum_pkg:
            drum_unit = 8500.0 if max_voltage_kv >= 11.0 else 3500.0
            drum_type = (
                "Non-Returnable Steel Drums (HT/EHV)"
                if max_voltage_kv >= 11.0
                else "IS 10418 Seasoned Wooden Cable Drums"
            )
            matched.append({
                "service_id": "PKG_AUTO_DRUM",
                "description": f"{drum_type} ({total_drums} drums)",
                "category": "PACKAGING",
                "quantity": total_drums,
                "unit_cost": drum_unit,
                "total_cost": round(drum_unit * total_drums, 2),
            })

        if not matched:
            return DEFAULT_SERVICE_FEE, [{
                "service_id": "STD_FACTORY_QA",
                "description": "Standard IS Routine & Factory QA Testing Fee",
                "category": "ROUTINE_TEST",
                "quantity": 1,
                "unit_cost": DEFAULT_SERVICE_FEE,
                "total_cost": DEFAULT_SERVICE_FEE,
            }]

        total = round(sum(m["total_cost"] for m in matched), 2)
        return total, matched

    def calculate_quote(
        self,
        matched_items: list[dict[str, Any]],
        testing_reqs: str = "",
        commercial_params: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        params = commercial_params or {}
        profile = get_company_profile() or {}

        default_margin_pct = float(
            params.get(
                "default_margin_pct",
                profile.get("default_margin_pct", round((MARGIN_MULTIPLIER - 1.0) * 100.0, 1)),
            )
        )
        cu_rate = float(params.get("copper_inr_per_kg", self.default_cu))
        al_rate = float(params.get("aluminium_inr_per_kg", self.default_al))
        freight_distance_km = max(0.0, float(params.get("freight_distance_km", 0.0)))
        freight_rate_per_drum_km = max(0.0, float(params.get("freight_rate_per_drum_km", 6.5)))
        transit_insurance_pct = max(0.0, float(params.get("transit_insurance_pct", 0.0)))
        payment_credit_days = max(0, int(params.get("payment_credit_days", 0)))
        annual_interest_rate_pct = max(0.0, float(params.get("annual_interest_rate_pct", 10.5)))
        emd_amount_inr = max(0.0, float(params.get("emd_amount_inr", 0.0)))
        pbg_pct = max(0.0, float(params.get("pbg_pct", 0.0)))
        per_line_overrides: dict[str, dict[str, Any]] = params.get("per_line_overrides") or {}

        logger.info("Pricing Agent: calculating deterministic BOM quote for %d BOQ items", len(matched_items))

        line_items: list[dict[str, Any]] = []
        total_material_base = 0.0
        total_material_quoted = 0.0
        total_drums = 0
        max_voltage_kv = 1.1

        for idx, item in enumerate(matched_items, start=1):
            sku_code = str(item.get("selected_sku") or "").strip()
            if sku_code.upper() == "NO_BID" or item.get("disposition") == "NO_BID":
                continue

            line_no = str(item.get("line_no") or idx)
            rfp_name = str(item.get("rfp_item_name") or f"BOQ Item {line_no}")
            line_ov = per_line_overrides.get(line_no) or per_line_overrides.get(str(idx)) or {}

            raw_qty = line_ov.get("quantity", item.get("quantity"))
            is_rate_contract = False
            if raw_qty is None or str(raw_qty).strip().lower() in ("null", "none", "", "rate contract", "as per boq"):
                qty = 1
                is_rate_contract = True
            elif isinstance(raw_qty, (int, float)) and raw_qty > 0:
                qty = int(round(raw_qty))
            else:
                parsed_q, _ = normalize_quantity_and_unit(str(raw_qty))
                if parsed_q is None:
                    qty = 1
                    is_rate_contract = True
                else:
                    qty = parsed_q

            sku_row = get_sku_by_id(sku_code)
            if sku_row:
                unit_price = self._adjust_price_for_metal_index(sku_row, cu_rate, al_rate)
                desc = f"[{sku_row['sku_id']}] {sku_row['description']}"
                std_drum_m = int(sku_row.get("std_drum_m") or 500)
                hsn_code = str(sku_row.get("hsn_code") or "854449")
                max_voltage_kv = max(max_voltage_kv, float(sku_row.get("voltage_kv") or 1.1))
            else:
                if not any(
                    kw in (rfp_name + " " + sku_code).lower()
                    for kw in ("cable", "wire", "conductor", "xlpe", "pvc", "armour", "cat6", "ptfe", "pair", "core")
                ):
                    continue
                desc, unit_price, hsn_code = self._estimate_mto_price(rfp_name, cu_rate, al_rate)
                std_drum_m = 500

            if line_ov.get("unit_price") is not None and float(line_ov["unit_price"]) > 0:
                unit_price = round(float(line_ov["unit_price"]), 2)

            line_margin_pct = float(line_ov.get("margin_pct", default_margin_pct))
            line_discount_pct = max(0.0, min(50.0, float(line_ov.get("discount_pct", 0.0))))

            quoted_unit_price = round(
                unit_price * (1.0 + line_margin_pct / 100.0) * (1.0 - line_discount_pct / 100.0),
                2,
            )

            drums = 0 if is_rate_contract or std_drum_m < 250 else math.ceil(qty / std_drum_m)
            total_drums += drums
            base_sub = round(unit_price * qty, 2)
            quoted_sub = round(quoted_unit_price * qty, 2)
            total_material_base += base_sub
            total_material_quoted += quoted_sub

            line_items.append({
                "line_no": line_no,
                "rfp_item_name": rfp_name,
                "sku_id": sku_row["sku_id"] if sku_row else "MTO_CUSTOM",
                "description": desc,
                "hsn_code": hsn_code,
                "unit_price": unit_price,
                "margin_pct": round(line_margin_pct, 2),
                "discount_pct": round(line_discount_pct, 2),
                "quoted_unit_price": quoted_unit_price,
                "quantity": qty,
                "drums": drums,
                "subtotal": base_sub,
                "quoted_subtotal": quoted_sub,
                "is_rate_contract": is_rate_contract,
            })

        total_material_base = round(total_material_base, 2)
        total_material_quoted = round(total_material_quoted, 2)
        service_cost, matched_services = self._calculate_service_costs(
            testing_reqs, total_drums=total_drums, max_voltage_kv=max_voltage_kv
        )
        services_quoted = round(service_cost * (1.0 + default_margin_pct / 100.0), 2)

        # Freight & Transit Insurance (Option 6)
        freight_haulage = 0.0
        if freight_distance_km > 0:
            effective_drums = max(1, total_drums)
            freight_haulage = round(max(4500.0, effective_drums * freight_distance_km * freight_rate_per_drum_km), 2)
        transit_insurance = round(total_material_quoted * (transit_insurance_pct / 100.0), 2)
        freight_cost = round(freight_haulage + transit_insurance, 2)

        # Working Capital Credit Days + EMD Lockup + PBG Bank Guarantee Finance Cost (Option 6)
        pre_finance_ex_gst = total_material_quoted + services_quoted + freight_cost
        credit_cost = round(
            pre_finance_ex_gst * (annual_interest_rate_pct / 100.0) * (payment_credit_days / 365.0),
            2,
        ) if payment_credit_days > 0 else 0.0
        emd_cost = round(
            emd_amount_inr * (annual_interest_rate_pct / 100.0) * (90.0 / 365.0),
            2,
        ) if emd_amount_inr > 0 else 0.0
        pbg_cost = round(
            (pre_finance_ex_gst * (pbg_pct / 100.0)) * 0.0125 * 1.5,  # 1.25% p.a. BG fee for 18 months
            2,
        ) if pbg_pct > 0 else 0.0
        finance_cost = round(credit_cost + emd_cost + pbg_cost, 2)

        base_total = round(total_material_base + service_cost, 2)
        final_ex_gst = round(pre_finance_ex_gst + finance_cost, 2)
        margin_amount = round((total_material_quoted - total_material_base) + (services_quoted - service_cost), 2)
        blended_margin_pct = round((margin_amount / base_total) * 100.0, 2) if base_total > 0 else default_margin_pct

        gst_amount = round(final_ex_gst * GST_RATE, 2)
        grand_total_incl_gst = round(final_ex_gst + gst_amount, 2)

        return {
            "line_items": line_items,
            "material_subtotal": total_material_base,
            "material_quoted_subtotal": total_material_quoted,
            "service_fees": service_cost,
            "matched_services": matched_services,
            "total_drums": total_drums,
            "base_total": base_total,
            "freight_cost": freight_cost,
            "finance_cost": finance_cost,
            "finance_breakdown": {
                "credit_days_cost": credit_cost,
                "emd_lockup_cost": emd_cost,
                "pbg_bg_commission": pbg_cost,
            },
            "margin_pct": blended_margin_pct,
            "margin_amount": margin_amount,
            "final_total_price": final_ex_gst,
            "gst_rate_pct": round(GST_RATE * 100, 1),
            "gst_amount": gst_amount,
            "grand_total_incl_gst": grand_total_incl_gst,
            "metal_index_basis": {
                "copper_inr_per_kg": cu_rate,
                "aluminium_inr_per_kg": al_rate,
            },
            "commercial_params": {
                "default_margin_pct": default_margin_pct,
                "copper_inr_per_kg": cu_rate,
                "aluminium_inr_per_kg": al_rate,
                "freight_distance_km": freight_distance_km,
                "freight_rate_per_drum_km": freight_rate_per_drum_km,
                "transit_insurance_pct": transit_insurance_pct,
                "payment_credit_days": payment_credit_days,
                "annual_interest_rate_pct": annual_interest_rate_pct,
                "emd_amount_inr": emd_amount_inr,
                "pbg_pct": pbg_pct,
                "per_line_overrides": per_line_overrides,
            },
        }
