# src/master_agent.py — Checkpointed LangGraph Multi-Agent Orchestrator
import logging
import sqlite3
from typing import Dict, List, TypedDict

from dotenv import load_dotenv
from langgraph.graph import END, StateGraph

from src.config import CHECKPOINT_DB_PATH, CONFIDENCE_THRESHOLD

load_dotenv()
logger = logging.getLogger(__name__)


class AgentState(TypedDict):
    # Discovery & Control
    portal_names: List[str]
    pdf_path: str
    skip_discovery: bool
    skip_decomposition: bool

    # Extraction outputs
    rfp_data: dict

    # Decomposition & PQR outputs
    technical_reqs: str
    testing_reqs: str
    commercial_reqs: str
    pqr_report: dict

    # Technical matching outputs
    selected_sku: List[dict]
    needs_human_review: bool

    # Pricing & Synthesis outputs
    commercial_params: dict
    final_quote: dict
    draft_response: str

    # Human-in-the-Loop controls
    technical_feedback: str
    sku_overrides: Dict[str, str]
    force_approve: bool
    human_review_notes: str


def _to_str(val) -> str:
    if val is None:
        return ""
    if isinstance(val, list):
        return "\n".join(str(x) for x in val)
    return str(val)


def discovery_node(state: AgentState) -> dict:
    logger.info("--- DISCOVERY NODE ---")
    if state.get("skip_discovery") or state.get("pdf_path"):
        return {}

    from src.config import PORTAL_URLS
    from src.discovery_agent import DiscoveryAgent, DiscoveryError

    portals = state.get("portal_names") or list(PORTAL_URLS.keys())
    try:
        pdf_path = DiscoveryAgent().run(portals)
        if not pdf_path:
            raise DiscoveryError("No accessible NIT packet downloaded")
        return {"pdf_path": pdf_path}
    except DiscoveryError as e:
        logger.error("Discovery failed: %s", e)
        return {"pdf_path": ""}


def extraction_node(state: AgentState) -> dict:
    logger.info("--- EXTRACTION NODE ---")
    existing = state.get("rfp_data", {})
    if existing and existing.get("title"):
        return {}

    pdf_path = state.get("pdf_path", "")
    if not pdf_path:
        return {"rfp_data": {"error": "No tender file path provided", "raw_text": ""}}

    from src.pdf_sales_agent import LocalPDFSalesAgent

    rfp_data = LocalPDFSalesAgent(pdf_path).extract_rfp_data()
    return {"rfp_data": rfp_data}


def decomposition_node(state: AgentState) -> dict:
    logger.info("--- DECOMPOSITION NODE ---")
    if state.get("skip_decomposition"):
        return {}

    rfp_data = state.get("rfp_data", {})
    raw_text = rfp_data.get("raw_text", "") or rfp_data.get("title", "Unknown RFP")

    from src.decomposition_agent import DecompositionAgent
    from src.pqr_agent import PQREligibilityAgent

    result = DecompositionAgent().decompose(raw_text, rfp_data=rfp_data)
    pqr_report = PQREligibilityAgent().evaluate(rfp_data)
    return {
        "technical_reqs": _to_str(result.get("material_reqs", raw_text)),
        "testing_reqs": _to_str(result.get("testing_reqs", raw_text)),
        "commercial_reqs": _to_str(result.get("commercial_reqs", "")),
        "pqr_report": pqr_report,
    }


def technical_node(state: AgentState) -> dict:
    logger.info("--- TECHNICAL NODE ---")
    from src.technical_agent import TechnicalAgent

    agent = TechnicalAgent()
    rfp_data = state.get("rfp_data", {})
    reqs = _to_str(state.get("technical_reqs", ""))
    if len(reqs.strip()) < 20:
        reqs = _to_str(rfp_data.get("raw_text", ""))

    sku_data = agent.analyze_specs_structured(
        rfp_snippet=reqs,
        rfp_data=rfp_data,
        feedback=_to_str(state.get("technical_feedback", "")),
        sku_overrides=state.get("sku_overrides") or {},
    )

    if not sku_data:
        sku_data = [{
            "line_no": "1",
            "rfp_item_name": "Unspecified Cable Requirement",
            "selected_sku": "GENERIC_4SQMM",
            "matched_description": "Generic 1.1kV 1 Core 4.0 sq.mm Copper PVC Cable",
            "quantity": None,
            "confidence": 40,
            "disposition": "MAKE_TO_ORDER_OR_REVIEW",
            "citation": "RFP",
            "reason": "No structured cable specification detected — manual review required.",
            "compliance_matrix": [],
            "alternatives": [],
        }]

    if state.get("force_approve"):
        needs_review = False
    else:
        needs_review = any(
            (item.get("confidence") or 0) < CONFIDENCE_THRESHOLD
            and item.get("disposition") not in ("NO_BID", "ENGINEER_APPROVED")
            for item in sku_data
        )

    if needs_review:
        logger.info("Low-confidence / deviation SKUs detected (< %d%%) — routing to HITL checkpoint", CONFIDENCE_THRESHOLD)

    return {"selected_sku": sku_data, "needs_human_review": needs_review}


def human_review_node(state: AgentState) -> dict:
    logger.info("--- HUMAN REVIEW CHECKPOINT APPROVED ---")
    return {"needs_human_review": False}


def pricing_node(state: AgentState) -> dict:
    logger.info("--- PRICING NODE ---")
    from src.pricing_agent import PricingAgent

    # Preserve EVERY distinct BOQ line item (never deduplicate separate feeders by SKU!)
    all_items = state.get("selected_sku", [])
    valid_items = [
        item
        for item in all_items
        if (item.get("selected_sku") or "").strip()
        and item.get("disposition") != "NO_BID"
    ]

    quote = PricingAgent().calculate_quote(
        valid_items,
        state.get("testing_reqs", ""),
        commercial_params=state.get("commercial_params") or {},
    )
    return {"final_quote": quote}


def synthesis_node(state: AgentState) -> dict:
    logger.info("--- SYNTHESIS NODE ---")
    from src.synthesis_agent import SynthesisAgent

    draft = SynthesisAgent().generate_proposal(
        rfp_data=state.get("rfp_data", {}),
        selected_sku=state.get("selected_sku", []),
        final_quote=state.get("final_quote", {}),
        commercial_reqs=state.get("commercial_reqs", ""),
    )
    return {"draft_response": draft}


def confidence_router(state: AgentState) -> str:
    return "human_review" if state.get("needs_human_review") else "pricing"


workflow = StateGraph(AgentState)
workflow.add_node("discovery",    discovery_node)
workflow.add_node("extraction",   extraction_node)
workflow.add_node("decompose",    decomposition_node)
workflow.add_node("technical",    technical_node)
workflow.add_node("human_review", human_review_node)
workflow.add_node("pricing",      pricing_node)
workflow.add_node("synthesis",    synthesis_node)

workflow.set_entry_point("discovery")
workflow.add_edge("discovery",  "extraction")
workflow.add_edge("extraction", "decompose")
workflow.add_edge("decompose",  "technical")
workflow.add_conditional_edges(
    "technical",
    confidence_router,
    {"human_review": "human_review", "pricing": "pricing"},
)
workflow.add_edge("human_review", "pricing")
workflow.add_edge("pricing",      "synthesis")
workflow.add_edge("synthesis",    END)

# Compile with durable SQLite checkpointer + native HITL interrupt before human_review
try:
    from langgraph.checkpoint.sqlite import SqliteSaver

    _ckpt_conn = sqlite3.connect(CHECKPOINT_DB_PATH, check_same_thread=False)
    checkpointer = SqliteSaver(_ckpt_conn)
    app = workflow.compile(checkpointer=checkpointer, interrupt_before=["human_review"])
    HAS_CHECKPOINTER = True
except Exception as _e:
    logger.warning("SqliteSaver unavailable (%s); falling back to MemorySaver", _e)
    from langgraph.checkpoint.memory import MemorySaver

    checkpointer = MemorySaver()
    app = workflow.compile(checkpointer=checkpointer, interrupt_before=["human_review"])
    HAS_CHECKPOINTER = True

NODE_PROGRESS = {
    "discovery":    10,
    "extraction":   25,
    "decompose":    40,
    "technical":    60,
    "human_review": 65,
    "pricing":      80,
    "synthesis":    100,
}
