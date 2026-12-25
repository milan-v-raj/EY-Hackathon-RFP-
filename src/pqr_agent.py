# src/pqr_agent.py — Automated Pre-Qualification Requirement (PQR) Go / No-Go Engine
import re
from typing import Any

from src.db import get_company_profile, list_certificates
from src.spec_engine import parse_cable_requirement

STANDARD_PATTERNS: list[tuple[str, str]] = [
    ("IS 7098-3", r"is[\s:]*7098\s*(?:\(?\s*part[\s\-]*3\s*\)?|-3)"),
    ("IS 7098-2", r"is[\s:]*7098\s*(?:\(?\s*part[\s\-]*2\s*\)?|-2)"),
    ("IS 7098-1", r"is[\s:]*7098\s*(?:\(?\s*part[\s\-]*1\s*\)?|-1)"),
    ("IS 1554-1", r"is[\s:]*1554"),
    ("IS 694",    r"is[\s:]*694\b"),
    ("IEC 60840", r"iec[\s:]*60840"),
    ("ISO 9001:2015", r"iso[\s:]*9001"),
    ("RDSO/SPN/TC/20", r"\brdso\b"),
]


class PQREligibilityAgent:
    """
    Evaluates Tender Pre-Qualification Requirements (PQR) against the manufacturer's
    `company_profile` and `certificate_vault` before/during bidding, producing a
    Go / Conditional-Go / No-Go scorecard and exact list of compliance certificates to attach.
    """

    def evaluate(
        self,
        rfp_data: dict[str, Any],
        selected_sku: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        profile = get_company_profile()
        certs = list_certificates()

        combined_text = " ".join([
            str(rfp_data.get("title") or ""),
            str(rfp_data.get("authority") or ""),
            str(rfp_data.get("pqr_summary") or ""),
            str(rfp_data.get("testing_summary") or ""),
            str(rfp_data.get("commercial_summary") or ""),
            str(rfp_data.get("raw_text") or "")[:12000],
        ])
        lower = combined_text.lower()

        checks: list[dict[str, Any]] = []
        matched_certs: dict[str, dict[str, Any]] = {}
        hard_fails = 0
        warnings = 0

        # 1. Max Voltage Capability Check
        req_voltages = [0.0]
        for item in (rfp_data.get("boq_items") or []):
            sp = parse_cable_requirement(str(item.get("description") or ""))
            if sp.get("voltage_kv"):
                req_voltages.append(float(sp["voltage_kv"]))
        for m in re.finditer(r"\b(\d+(?:\.\d+)?)\s*kv\b", lower):
            v = float(m.group(1))
            if v <= 400:
                req_voltages.append(v)
        max_req_kv = max(req_voltages) if max(req_voltages) > 0 else 1.1
        factory_max_kv = float(profile.get("max_voltage_kv") or 132.0)

        if max_req_kv <= factory_max_kv:
            checks.append({
                "criterion": "Factory Voltage Manufacturing Ceiling",
                "required": f"Up to {max_req_kv:g} kV",
                "company_status": f"Qualified up to {factory_max_kv:g} kV",
                "status": "PASS",
                "detail": "Within factory extrusion & CCV line qualification range.",
            })
        else:
            hard_fails += 1
            checks.append({
                "criterion": "Factory Voltage Manufacturing Ceiling",
                "required": f"{max_req_kv:g} kV",
                "company_status": f"Max {factory_max_kv:g} kV",
                "status": "FAIL",
                "detail": f"Tender requires {max_req_kv:g} kV exceeding factory ceiling ({factory_max_kv:g} kV).",
            })

        # 2. Governing Standards & BIS / ISO / RDSO Licenses
        detected_standards: list[str] = []
        for std_label, pat in STANDARD_PATTERNS:
            if re.search(pat, lower, re.IGNORECASE):
                detected_standards.append(std_label)

        # Infer governing IS standard by voltage if not explicitly spelled out
        if not any(s.startswith(("IS ", "IEC ")) for s in detected_standards):
            if max_req_kv >= 66.0:
                detected_standards.append("IEC 60840")
            elif max_req_kv >= 11.0:
                detected_standards.append("IS 7098-2")
            else:
                detected_standards.append("IS 694")

        # Always attach ISO 9001 quality certificate if active
        for c in certs:
            if c.get("cert_type") == "ISO_QUALITY" and c.get("computed_status") != "EXPIRED":
                matched_certs[c["cert_id"]] = c

        for std in detected_standards:
            found = [
                c for c in certs
                if std.lower() in str(c.get("standard_code") or "").lower()
                or std.lower() in str(c.get("title") or "").lower()
            ]
            active_match = next((c for c in found if c.get("computed_status") != "EXPIRED"), None)
            if active_match:
                matched_certs[active_match["cert_id"]] = active_match
                if active_match.get("computed_status") == "EXPIRING_SOON":
                    warnings += 1
                    checks.append({
                        "criterion": f"Compliance License ({std})",
                        "required": f"Valid {std} certificate",
                        "company_status": f"{active_match['certificate_no']} (Expires {active_match['valid_until']})",
                        "status": "WARN",
                        "detail": f"Active certificate expires in {active_match.get('days_remaining')} days — initiate renewal.",
                    })
                else:
                    checks.append({
                        "criterion": f"Compliance License ({std})",
                        "required": f"Valid {std} certificate",
                        "company_status": f"{active_match['certificate_no']} (Valid until {active_match['valid_until']})",
                        "status": "PASS",
                        "detail": f"Verified active license from {active_match['issuing_body']}.",
                    })
            else:
                hard_fails += 1
                checks.append({
                    "criterion": f"Compliance License ({std})",
                    "required": f"Valid {std} license/approval",
                    "company_status": "Missing or Expired in Vault",
                    "status": "FAIL",
                    "detail": f"No active {std} certificate found in Certificate Vault.",
                })

        # 3. CPRI / ERDA Type Test Requirement (for HT/EHV >= 11kV or explicit mention)
        needs_type_test = max_req_kv >= 11.0 or any(k in lower for k in ("cpri", "erda", "type test"))
        if needs_type_test:
            tt_certs = [
                c for c in certs
                if c.get("cert_type") in ("CPRI_TYPE_TEST", "ERDA_TYPE_TEST")
                and c.get("computed_status") != "EXPIRED"
                and float(c.get("max_voltage_kv") or 0) >= max_req_kv
            ]
            if tt_certs:
                best_tt = sorted(tt_certs, key=lambda x: float(x.get("max_voltage_kv") or 0))[0]
                matched_certs[best_tt["cert_id"]] = best_tt
                checks.append({
                    "criterion": "Accredited CPRI / ERDA Type Test (< 5 Years)",
                    "required": f"Valid Type Test for >= {max_req_kv:g} kV",
                    "company_status": f"{best_tt['certificate_no']} (up to {best_tt['max_voltage_kv']:g} kV)",
                    "status": "PASS",
                    "detail": f"Active type test dossier ready for submission ({best_tt['issuing_body']}).",
                })
            else:
                warnings += 1
                checks.append({
                    "criterion": "Accredited CPRI / ERDA Type Test (< 5 Years)",
                    "required": f"Valid Type Test for {max_req_kv:g} kV",
                    "company_status": "No exact voltage-class type test in vault",
                    "status": "WARN",
                    "detail": "Budget CPRI/ERDA witness type-test fee or confirm waiver before bid submission.",
                })

        # 4. Annual Turnover Financial Eligibility Check
        turnover_m = re.search(
            r"turnover[^\d]{0,40}(?:rs\.?|inr|₹)?\s*([\d,]+(?:\.\d+)?)\s*(crore|cr\b|lakh|million)",
            lower,
        )
        company_turnover_cr = float(profile.get("annual_turnover_cr") or 850.0)
        if turnover_m:
            raw_num = float(turnover_m.group(1).replace(",", ""))
            unit = turnover_m.group(2)
            req_cr = raw_num / 100.0 if "lakh" in unit else (raw_num * 0.85 if "million" in unit else raw_num)
            if company_turnover_cr >= req_cr:
                checks.append({
                    "criterion": "Financial Turnover PQR",
                    "required": f">= ₹{req_cr:,.1f} Cr avg. annual turnover",
                    "company_status": f"₹{company_turnover_cr:,.1f} Cr audited turnover",
                    "status": "PASS",
                    "detail": "Exceeds tender minimum financial turnover threshold.",
                })
            else:
                hard_fails += 1
                checks.append({
                    "criterion": "Financial Turnover PQR",
                    "required": f">= ₹{req_cr:,.1f} Cr avg. annual turnover",
                    "company_status": f"₹{company_turnover_cr:,.1f} Cr audited turnover",
                    "status": "FAIL",
                    "detail": "Company turnover is below minimum tender PQR (Consortium/JV required).",
                })
        else:
            checks.append({
                "criterion": "Financial Capacity & Experience",
                "required": "Standard OEM Financial Standing",
                "company_status": f"₹{company_turnover_cr:,.0f} Cr turnover • {profile.get('years_experience', 18)} yrs OEM • {profile.get('past_supply_km', 4200):,.0f} km supplied",
                "status": "PASS",
                "detail": "No restrictive turnover barrier detected; OEM profile meets standard PSU norms.",
            })

        # Compute overall Go / No-Go decision & 0-100 score
        base_score = 100 - (hard_fails * 32) - (warnings * 12)
        score = max(10, min(100, base_score))

        if hard_fails > 0 or score < 55:
            decision = "NO_GO"
            recommendation = "Disqualifying eligibility gap detected — review missing licenses, voltage ceiling, or consortium requirement before bidding."
        elif warnings > 0 or score < 80:
            decision = "CONDITIONAL_GO"
            recommendation = "Eligible to bid with conditions — verify expiring certificates or type-test waiver prior to final upload."
        else:
            decision = "GO"
            recommendation = "Fully Qualified — all technical, statutory (BIS/CPRI), and financial PQR gates satisfied."

        return {
            "decision": decision,
            "score": score,
            "recommendation": recommendation,
            "company_name": profile.get("company_name", "Apex Industrial Cables Ltd."),
            "max_voltage_required_kv": max_req_kv,
            "checks": checks,
            "matched_certificates": list(matched_certs.values()),
        }
