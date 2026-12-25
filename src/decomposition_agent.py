# src/decomposition_agent.py — Structured Requirement Decomposer
import json
import logging
import os

from dotenv import load_dotenv
from langchain_core.prompts import PromptTemplate
from langchain_groq import ChatGroq

from src.config import LLM_MODEL, LLM_TEMPERATURE, MAX_DECOMP_CHARS
from src.utils.json_utils import extract_json
from src.utils.retry import invoke_with_retry

load_dotenv()
logger = logging.getLogger(__name__)


class DecompositionAgent:
    """
    Splits tender data into focused Material, Testing, and Commercial streams.
    Fast-paths when structured sections were already extracted by TenderDocumentParser,
    avoiding redundant lossy LLM re-summarization of BOQ items.
    """

    def __init__(self):
        load_dotenv(override=True)
        if "GROQ_API_KEY" not in os.environ:
            raise ValueError("GROQ_API_KEY missing from environment")
        self.llm = ChatGroq(model=LLM_MODEL, temperature=LLM_TEMPERATURE)

    def decompose(self, raw_text: str, rfp_data: dict | None = None) -> dict:
        rfp_data = rfp_data or {}
        boq_items = rfp_data.get("boq_items") or []
        testing_sum = str(rfp_data.get("testing_summary") or "").strip()
        comm_sum = str(rfp_data.get("commercial_summary") or "").strip()

        # If structured multi-pass parser already extracted BOQ items, preserve them directly!
        if boq_items:
            mat_lines = []
            for it in boq_items:
                q_str = f"{it['quantity']} {it.get('unit', 'm')}" if it.get("quantity") else "Rate Contract"
                mat_lines.append(
                    f"Item {it.get('line_no', '?')} [{it.get('citation', 'BOQ')}]: "
                    f"{it.get('description', '')} | Quantity: {q_str}"
                )
            logger.info("Decomposition fast-path: preserved %d structured BOQ items", len(boq_items))
            return {
                "material_reqs": "\n".join(mat_lines),
                "testing_reqs": testing_sum or raw_text[:4000] or "Standard IS routine and acceptance tests",
                "commercial_reqs": comm_sum or "Standard government procurement terms",
            }

        trimmed = (raw_text or "")[:MAX_DECOMP_CHARS]
        logger.info("Decomposition Agent: splitting %d chars of RFP text", len(trimmed))

        prompt = PromptTemplate(
            template="""You are a Tender Document Analyst. Extract three distinct sections from the tender text below.
Preserve EVERY distinct cable/wire line item, exact conductor size, core/pair count, voltage grade, metal (Cu/Al), insulation, armour, IS/IEC standard, and exact quantity!

1. material_reqs: Numbered list of all cable/wire items with full technical specs and exact quantities.
2. testing_reqs: All quality tests, routine/acceptance/type tests, IS:10810 flammability, spark test, resistance, TPI/CPRI certifications.
3. commercial_reqs: Delivery schedule, payment terms, warranty period, EMD/PBG, FOR/freight basis.

Return ONLY valid JSON (no markdown fences):
{{
    "material_reqs": "...",
    "testing_reqs": "...",
    "commercial_reqs": "..."
}}

TENDER TEXT:
{raw_text}
""",
            input_variables=["raw_text"],
        )

        chain = prompt | self.llm
        try:
            response = invoke_with_retry(chain, {"raw_text": trimmed})
            result = extract_json(response.content)
            if isinstance(result, dict):
                return result
        except Exception as e:
            logger.warning("Decomposition failed (%s); using raw_text fallback", e)

        return {
            "material_reqs": trimmed,
            "testing_reqs": trimmed,
            "commercial_reqs": "",
        }
