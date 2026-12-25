# src/synthesis_agent.py — Techno-Commercial Proposal & Deviation Schedule Compiler
import logging
import os
import time
from typing import Any

from dotenv import load_dotenv
from langchain_core.prompts import PromptTemplate
from langchain_groq import ChatGroq

from src.config import LLM_MODEL
from src.utils.retry import invoke_with_retry

load_dotenv()
logger = logging.getLogger(__name__)


class SynthesisAgent:
    """
    Compiles matched engineering SKUs, GTP compliance/deviation records, and
    commercial BOM + GST quotes into a formal Techno-Commercial Bid Proposal.
    """

    def __init__(self):
        load_dotenv(override=True)
        if "GROQ_API_KEY" not in os.environ:
            raise ValueError("GROQ_API_KEY missing from environment")
        self.llm = ChatGroq(model=LLM_MODEL, temperature=0.2)

    def generate_proposal(
        self,
        rfp_data: dict[str, Any],
        selected_sku: list[dict[str, Any]],
        final_quote: dict[str, Any],
        commercial_reqs: str = "",
    ) -> str:
        logger.info("Synthesis Agent: drafting proposal for '%s'", rfp_data.get("title"))

        tech_summary = self._format_tech_summary(selected_sku)
        deviation_schedule = self._format_deviation_schedule(selected_sku)
        pricing_table = self._format_pricing_table(final_quote)
        today = time.strftime("%d %B %Y")

        prompt = PromptTemplate(
            template="""You are a Principal Bid & Proposals Director at an ISO 9001 / BIS-licensed industrial cable manufacturer.
Write a formal, submission-ready Techno-Commercial Bid Proposal in Markdown for the tender below.

TENDER DETAILS:
- Reference No: {ref_no}
- Title: {title}
- Issuing Authority: {authority}
- Submission Deadline: {deadline}
- Date of Offer: {today}

TECHNICAL SOLUTION & SKU SCHEDULE:
{tech_summary}

SCHEDULE OF TECHNICAL DEVIATIONS (GTP):
{deviation_schedule}

COMMERCIAL PRICE SCHEDULE (INR, HSN 8544):
{pricing_table}

TENDER COMMERCIAL & ELIGIBILITY TERMS:
{commercial_reqs}

INSTRUCTIONS:
1. Include a formal header block (To, Tender Ref, Subject, Date: {today}).
2. Section 1 — Executive Summary: Confirm manufacturing capability, BIS/IEC conformance, and quality assurance.
3. Section 2 — Technical Compliance & GTP Statement: Summarize each offered SKU and include the Schedule of Technical Deviations accurately (write "NIL Technical Deviations" ONLY if the deviation schedule says NIL).
4. Section 3 — Commercial Price Schedule: Reproduce the EXACT Markdown pricing table provided above without changing a single digit. State IEEMA metal index basis (Cu ₹{cu_rate}/kg, Al ₹{al_rate}/kg).
5. Section 4 — Delivery, Testing, Warranty & Validity Terms: Delivery "8–12 weeks from Purchase Order / GTP approval", Warranty "18 months from supply or 12 months from commissioning", Bid Validity "90 days", unless tender commercial requirements specify stricter terms. Never output bracketed placeholders.
6. Sign off professionally from "Techno-Commercial Bid Desk — Autonomous RFP Platform".""",
            input_variables=[
                "ref_no", "title", "authority", "deadline", "today",
                "tech_summary", "deviation_schedule", "pricing_table",
                "commercial_reqs", "cu_rate", "al_rate",
            ],
        )

        metal = final_quote.get("metal_index_basis") or {}
        try:
            response = invoke_with_retry(
                prompt | self.llm,
                {
                    "ref_no": rfp_data.get("tender_ref_no") or rfp_data.get("rfp_id", "NIT"),
                    "title": rfp_data.get("title", "Cable Supply Tender"),
                    "authority": rfp_data.get("authority", "Procurement Authority"),
                    "deadline": rfp_data.get("deadline", "As per NIT"),
                    "today": today,
                    "tech_summary": tech_summary,
                    "deviation_schedule": deviation_schedule,
                    "pricing_table": pricing_table,
                    "commercial_reqs": commercial_reqs or "Standard PSU/Government GCC & SCC terms apply.",
                    "cu_rate": metal.get("copper_inr_per_kg", 845.0),
                    "al_rate": metal.get("aluminium_inr_per_kg", 235.0),
                },
            )
            import re
            cleaned = re.sub(r"<think>.*?</think>", "", response.content or "", flags=re.DOTALL).strip()
            return cleaned
        except Exception as e:
            logger.warning("Synthesis LLM fallback triggered: %s", e)
            return self._format_fallback(rfp_data, tech_summary, deviation_schedule, pricing_table, today)

    @staticmethod
    def _format_tech_summary(selected_sku: list[dict[str, Any]]) -> str:
        lines = []
        for idx, item in enumerate(selected_sku, 1):
            lines.append(
                f"{idx}. BOQ Line {item.get('line_no', idx)} [{item.get('citation', 'BOQ')}]: {item.get('rfp_item_name', 'Item')}\n"
                f"   - Offered SKU: {item.get('selected_sku', 'N/A')} ({item.get('matched_description', '')})\n"
                f"   - Disposition: {item.get('disposition', 'STANDARD_MATCH')} | Engineering Confidence: {item.get('confidence', 0)}%\n"
                f"   - Notes: {item.get('reason', 'Compliant')}"
            )
        return "\n\n".join(lines) or "No eligible cable items."

    @staticmethod
    def _format_deviation_schedule(selected_sku: list[dict[str, Any]]) -> str:
        devs = []
        for idx, item in enumerate(selected_sku, 1):
            for row in item.get("compliance_matrix") or []:
                if row.get("status") in ("MINOR_DEVIATION", "HARD_DEVIATION", "UNVERIFIED_IN_DATASHEET"):
                    devs.append(
                        f"- Line {item.get('line_no', idx)} ({row['parameter']}): "
                        f"Tender Required = {row['required']} | Offered = {row['offered']} [{row['status']}]"
                    )
        return "\n".join(devs) if devs else "NIL Technical Deviations — 100% conformance to governing IS/IEC specifications."

    @staticmethod
    def _format_pricing_table(quote: dict[str, Any]) -> str:
        rows = []
        for i, item in enumerate(quote.get("line_items", []), 1):
            qty_label = "Rate Contract" if item.get("is_rate_contract") else f"{item.get('quantity', 1):,} m"
            u_rate = item.get("quoted_unit_price", item.get("unit_price", 0))
            amt = item.get("quoted_subtotal", item.get("subtotal", 0))
            rows.append(
                f"| {item.get('line_no', i)} | {item.get('description', '')[:48]} | {item.get('hsn_code', '8544')} "
                f"| {u_rate:,.2f} | {qty_label} | {amt:,.2f} |"
            )
        for svc in quote.get("matched_services", []):
            rows.append(
                f"| SVC | {svc.get('description', '')[:48]} | 9983 | {svc.get('unit_cost', 0):,.2f} "
                f"| {svc.get('quantity', 1)} | {svc.get('total_cost', 0):,.2f} |"
            )

        base = quote.get("base_total", 0.0)
        freight = quote.get("freight_cost", 0.0)
        finance = quote.get("finance_cost", 0.0)
        margin = quote.get("margin_amount", 0.0)
        ex_gst = quote.get("final_total_price", 0.0)
        gst = quote.get("gst_amount", 0.0)
        grand = quote.get("grand_total_incl_gst", ex_gst)

        header = (
            "| Line | Description | HSN/SAC | Unit Rate (INR) | Qty | Amount (INR) |\n"
            "|---|---|---|---|---:|---:|"
        )
        extra_lines = ""
        if freight > 0:
            extra_lines += f"\n| — | FOR Freight & Transit Insurance | — | — | — | {freight:,.2f} |"
        if finance > 0:
            extra_lines += f"\n| — | Working Capital Credit & EMD/PBG Finance Cost | — | — | — | {finance:,.2f} |"

        footer = (
            f"\n| — | **Base Cost (Material + Testing/Packing)** | — | — | — | **{base:,.2f}** |"
            f"\n| — | **Commercial Margin ({quote.get('margin_pct', 22)}% Blended)** | — | — | — | **{margin:,.2f}** |"
            f"{extra_lines}"
            f"\n| — | **Total Ex-GST Quote Value** | — | — | — | **{ex_gst:,.2f}** |"
            f"\n| — | **GST @ {quote.get('gst_rate_pct', 18)}%** | — | — | — | **{gst:,.2f}** |"
            f"\n| — | **GRAND TOTAL (Landed Incl. GST)** | — | — | — | **{grand:,.2f}** |"
        )
        return header + "\n" + "\n".join(rows) + footer

    @staticmethod
    def _format_fallback(
        rfp_data: dict[str, Any],
        tech_summary: str,
        deviation_schedule: str,
        pricing_table: str,
        today: str,
    ) -> str:
        return (
            f"# TECHNO-COMMERCIAL BID PROPOSAL\n\n"
            f"**To:** {rfp_data.get('authority', 'Procurement Officer')}  \n"
            f"**Subject:** Response to {rfp_data.get('title', 'Tender')}  \n"
            f"**Date:** {today}\n\n"
            f"## 1. Executive Summary\n"
            f"We are pleased to submit our formal techno-commercial offer for the supply, testing, and delivery of cables as specified.\n\n"
            f"## 2. Technical Solution & Compliance\n{tech_summary}\n\n"
            f"### Schedule of Technical Deviations\n{deviation_schedule}\n\n"
            f"## 3. Commercial Price Schedule (INR)\n{pricing_table}\n\n"
            f"## 4. Terms & Conditions\n"
            f"- **Delivery:** 8–12 weeks from receipt of technically & commercially clear Purchase Order.\n"
            f"- **Warranty:** 18 months from dispatch or 12 months from commissioning, whichever is earlier.\n"
            f"- **Offer Validity:** 90 days from bid due date.\n\n"
            f"Sincerely,  \n**Techno-Commercial Bid Desk**"
        )
