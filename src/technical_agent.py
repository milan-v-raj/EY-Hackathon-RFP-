# src/technical_agent.py — Per-Line-Item Hybrid RAG + Parametric Constraint Technical Matcher
import logging
import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

# Text embeddings never need torchvision; prevents global torchvision ABI collisions
os.environ.setdefault("TRANSFORMERS_NO_TORCHVISION", "1")

from dotenv import load_dotenv
from langchain_chroma import Chroma
from langchain_core.prompts import PromptTemplate
from langchain_groq import ChatGroq
from langchain_huggingface import HuggingFaceEmbeddings

from src.config import (
    CATALOGUE_DB_PATH,
    EMBEDDING_DEVICE,
    EMBEDDING_MODEL,
    LLM_MODEL,
    LLM_TEMPERATURE,
    TENDERS_DB_PATH,
)
from src.db import get_sku_by_id, list_all_skus
from src.document_parser import normalize_quantity_and_unit
from src.spec_engine import parse_cable_requirement, rank_candidates_for_item, score_sku_against_spec
from src.utils.json_utils import extract_json
from src.utils.retry import invoke_with_retry
from src.verification_engine import run_adversarial_gtp_critic

load_dotenv()
logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def _get_shared_embeddings() -> HuggingFaceEmbeddings | None:
    logger.info("Loading embedding model: %s ...", EMBEDDING_MODEL)
    try:
        return HuggingFaceEmbeddings(
            model_name=EMBEDDING_MODEL,
            model_kwargs={"device": EMBEDDING_DEVICE},
            encode_kwargs={"normalize_embeddings": True},
        )
    except Exception as e:
        logger.warning("Dense embedding model unavailable (%s); continuing with Parametric + BM25 engine", e)
        return None


def _open_chroma(path: str) -> Chroma | None:
    if not Path(path).exists():
        return None
    emb = _get_shared_embeddings()
    if emb is None:
        return None
    try:
        db = Chroma(
            persist_directory=path,
            embedding_function=emb,
            collection_metadata={"hnsw:space": "cosine"},
        )
        if db._collection.count() == 0:
            return None
        return db
    except Exception as e:
        logger.warning("Could not open ChromaDB at %s: %s", path, e)
        return None


class TechnicalAgent:
    """
    Production Technical Specification Matcher:
      1. Splits requirements into distinct BOQ line items (preserving every feeder/row!).
      2. Runs per-item Parametric Hard-Constraint + BM25 Ranking (`spec_engine`) across all SKUs.
      3. Runs per-item Dense BGE-M3 Datasheet RAG (`vectordb_catalogue`) + Tender-Isolated
         GTP Context (`vectordb_tenders` strictly filtered by `rfp_id`).
      4. Produces calibrated engineering confidence scores, Top-3 alternative SKUs for HITL,
         and an attribute-by-attribute GTP Compliance & Deviation Matrix per line item.
    """

    def __init__(self):
        load_dotenv(override=True)
        self.embedding_fn = _get_shared_embeddings()
        self.catalogue_db = _open_chroma(CATALOGUE_DB_PATH)
        self.tenders_db = _open_chroma(TENDERS_DB_PATH)

        if "GROQ_API_KEY" not in os.environ:
            raise ValueError("GROQ_API_KEY missing from environment")
        self.llm = ChatGroq(model=LLM_MODEL, temperature=LLM_TEMPERATURE)
        self._llm_auth_failed = False

    def _retrieve_item_context(self, item_query: str, rfp_id: str | None = None) -> str:
        """Per-item vector retrieval with strict rfp_id isolation on tenders_db."""
        seen = set()
        snippets = []

        if self.catalogue_db is not None:
            try:
                for doc in self.catalogue_db.similarity_search(item_query, k=4):
                    h = hash(doc.page_content[:120])
                    if h not in seen:
                        seen.add(h)
                        snippets.append(f"[Catalogue] {doc.page_content[:500]}")
            except Exception as e:
                logger.debug("Catalogue RAG failed: %s", e)

        if self.tenders_db is not None and rfp_id:
            try:
                for doc in self.tenders_db.similarity_search(
                    item_query, k=3, filter={"rfp_id": rfp_id}
                ):
                    h = hash(doc.page_content[:120])
                    if h not in seen:
                        seen.add(h)
                        snippets.append(f"[Tender Spec] {doc.page_content[:500]}")
            except Exception as e:
                logger.debug("Isolated tender RAG failed: %s", e)

        return "\n".join(snippets)

    def _extract_line_items_from_text(self, rfp_snippet: str) -> list[dict[str, Any]]:
        """Decompose free-text material requirements into distinct line items via LLM if structured boq_items not provided."""
        prompt = PromptTemplate(
            template="""Extract each distinct electrical cable or wire requirement from the text below into a JSON array.
Skip non-cable items (transformers, panels, isolators, civil work). Keep separate BOQ items separate.
Convert km to meters (e.g. 5 km -> 5000). Use null if quantity is not stated.

TEXT:
{text}

Return ONLY valid JSON array:
[
  {{
    "line_no": "1",
    "description": "full cable technical specification",
    "quantity": 5000,
    "citation": "Section/Page if stated"
  }}
]""",
            input_variables=["text"],
        )
        try:
            resp = invoke_with_retry(prompt | self.llm, {"text": rfp_snippet[:14000]})
            items = extract_json(resp.content)
            if isinstance(items, dict):
                items = [items]
            if isinstance(items, list) and items:
                return items
        except Exception as e:
            logger.warning("LLM line-item split fallback used: %s", e)

        # Deterministic regex line fallback
        lines = [ln.strip() for ln in rfp_snippet.splitlines() if len(ln.strip()) > 15]
        return [{"line_no": str(i), "description": ln, "quantity": None, "citation": "RFP"} for i, ln in enumerate(lines[:15], 1)]

    def analyze_specs_structured(
        self,
        rfp_snippet: str,
        rfp_data: dict[str, Any] | None = None,
        feedback: str = "",
        sku_overrides: dict[str, str] | None = None,
    ) -> list[dict[str, Any]]:
        rfp_data = rfp_data or {}
        sku_overrides = sku_overrides or {}
        rfp_id = rfp_data.get("rfp_id")
        catalog_rows = list_all_skus()

        boq_items = rfp_data.get("boq_items") or []
        if not boq_items:
            boq_items = self._extract_line_items_from_text(rfp_snippet)

        logger.info("Technical Agent: evaluating %d distinct BOQ line items", len(boq_items))
        results: list[dict[str, Any]] = []

        for idx, item in enumerate(boq_items, start=1):
            line_no = str(item.get("line_no") or idx)
            desc = str(item.get("description") or item.get("rfp_item_name") or "").strip()
            if not desc:
                continue

            raw_qty = item.get("quantity")
            if isinstance(raw_qty, (int, float)) and raw_qty > 0:
                qty_val = int(round(raw_qty))
            elif raw_qty is None:
                qty_val, _ = normalize_quantity_and_unit(
                    re.search(r"quantity:\s*([^\n|]+)", desc, re.I).group(1)
                    if re.search(r"quantity:\s*([^\n|]+)", desc, re.I)
                    else ""
                )
            else:
                qty_val, _ = normalize_quantity_and_unit(str(raw_qty), str(item.get("unit") or "m"))

            req_spec, top_candidates = rank_candidates_for_item(desc, catalog_rows, top_k=5)
            if not top_candidates:
                continue

            best = top_candidates[0]
            override_key = line_no if line_no in sku_overrides else (str(idx) if str(idx) in sku_overrides else None)

            # 1. Explicit Engineer SKU Override from HITL Workbench
            if override_key:
                chosen_id = sku_overrides[override_key].strip()
                if chosen_id.upper() == "NO_BID":
                    results.append({
                        "line_no": line_no,
                        "rfp_item_name": desc,
                        "selected_sku": "NO_BID",
                        "matched_description": "Engineer marked item as Regret / No-Bid",
                        "quantity": qty_val,
                        "confidence": 100,
                        "disposition": "NO_BID",
                        "citation": str(item.get("citation") or "BOQ"),
                        "reason": "Explicitly excluded (No-Bid) during engineering review.",
                        "compliance_matrix": [],
                        "alternatives": [
                            {"sku_id": c["sku_id"], "description": c["description"], "unit_price": c["unit_price"], "confidence": c["confidence"]}
                            for c in top_candidates[:4]
                        ],
                    })
                    continue

                sku_row = get_sku_by_id(chosen_id)
                if sku_row:
                    ev = score_sku_against_spec(req_spec, sku_row, bm25_norm=1.0)
                    results.append({
                        "line_no": line_no,
                        "rfp_item_name": desc,
                        "selected_sku": sku_row["sku_id"],
                        "matched_description": sku_row["description"],
                        "quantity": qty_val,
                        "confidence": max(85, ev["confidence"]),  # Engineer sign-off approves match
                        "disposition": "ENGINEER_APPROVED",
                        "citation": str(item.get("citation") or "BOQ"),
                        "reason": f"Engineer approved SKU {sku_row['sku_id']} ({sku_row['description']}).",
                        "compliance_matrix": ev["compliance_matrix"],
                        "alternatives": [
                            {"sku_id": c["sku_id"], "description": c["description"], "unit_price": c["unit_price"], "confidence": c["confidence"]}
                            for c in top_candidates[:4]
                        ],
                    })
                    continue

            # 2. If engineer gave natural-language feedback OR top candidates are close, allow LLM tie-break within top-5
            if not self._llm_auth_failed and (feedback.strip() or (len(top_candidates) >= 2 and abs(top_candidates[0]["confidence"] - top_candidates[1]["confidence"]) <= 8)):
                rag_ctx = self._retrieve_item_context(desc, rfp_id=rfp_id)
                cand_block = "\n".join(
                    f"- {c['sku_id']} (Parametric Score {c['confidence']}%): {c['description']} | "
                    f"Hard Issues: {c['hard_violations'] or 'None'} | Deviations: {c['soft_deviations'] or 'None'}"
                    for c in top_candidates
                )
                tie_prompt = PromptTemplate(
                    template="""You are a Chief Cable Design Engineer selecting the best catalog SKU for a single BOQ item.
BOQ ITEM {line_no}: {desc}
ENGINEER FEEDBACK (HIGHEST PRIORITY): {feedback}

TOP PARAMETRIC CANDIDATES:
{cand_block}

DATASHEET & TENDER CONTEXT:
{rag_ctx}

Pick ONE `sku_id` strictly from TOP PARAMETRIC CANDIDATES above and write a concise 1-sentence engineering justification (`reason`) noting compliance or exact deviations.
Return ONLY JSON: {{"selected_sku": "SKU_ID", "reason": "..."}}""",
                    input_variables=["line_no", "desc", "feedback", "cand_block", "rag_ctx"],
                )
                try:
                    resp = invoke_with_retry(
                        tie_prompt | self.llm,
                        {
                            "line_no": line_no,
                            "desc": desc,
                            "feedback": feedback or "None",
                            "cand_block": cand_block,
                            "rag_ctx": rag_ctx[:2500] or "Standard IS/IEC specs",
                        },
                    )
                    parsed_choice = extract_json(resp.content)
                    if isinstance(parsed_choice, dict):
                        picked_id = str(parsed_choice.get("selected_sku") or "").strip()
                        matched_cand = next((c for c in top_candidates if c["sku_id"] == picked_id), None)
                        if matched_cand:
                            best = matched_cand
                            best["llm_reason"] = str(parsed_choice.get("reason") or "")
                            if feedback.strip() and not best["hard_violations"]:
                                best["confidence"] = max(80, best["confidence"])
                                best["disposition"] = "ENGINEER_APPROVED"
                except Exception as e:
                    if any(k in str(e).lower() for k in ("401", "expired_api_key", "invalid_api_key", "invalid api key")):
                        self._llm_auth_failed = True
                        logger.warning("Groq API key expired/invalid (401) — continuing batch with deterministic parametric engine")
                    else:
                        logger.debug("LLM candidate refinement skipped on item %s: %s", line_no, e)

            # Re-verify winning candidate against retrieved PDF Datasheet chunks to resolve or confirm UNVERIFIED_IN_DATASHEET
            rag_ctx = ""
            best_sku_row = get_sku_by_id(best["sku_id"])
            if best.get("unverified_clauses") and best_sku_row:
                rag_ctx = self._retrieve_item_context(f"{best['sku_id']} {desc}", rfp_id=rfp_id)
                if rag_ctx:
                    best = score_sku_against_spec(
                        req_spec,
                        best_sku_row,
                        bm25_norm=1.0,
                        datasheet_context=rag_ctx,
                    )

            # 3. Independent Adversarial GTP Critic Pass (runs on HT/EHV >=11kV or items with unverified/deviation flags)
            critic_verdict = "APPROVED" if not (best["hard_violations"] or best.get("unverified_clauses")) else "FLAGGED_RISK"
            critic_finding = "Deterministic parametric & datasheet invariants verified."
            needs_critic_llm = (
                not self._llm_auth_failed
                and best_sku_row is not None
                and (
                    (req_spec.get("voltage_kv") or 0) >= 11.0
                    or bool(best.get("unverified_clauses"))
                    or bool(best.get("soft_deviations"))
                )
            )
            if needs_critic_llm and best_sku_row is not None:
                if not rag_ctx:
                    rag_ctx = self._retrieve_item_context(desc, rfp_id=rfp_id)
                critic_res = run_adversarial_gtp_critic(
                    llm=self.llm,
                    item_desc=desc,
                    sku_row=best_sku_row,
                    datasheet_ctx=rag_ctx,
                    tender_ctx=str(rfp_data.get("testing_summary") or ""),
                )
                if critic_res.get("verdict") in ("APPROVED", "FLAGGED_RISK"):
                    critic_verdict = critic_res["verdict"]
                    critic_finding = critic_res["finding"]

            # Build deterministic engineering reason if LLM tie-break wasn't needed
            if best.get("llm_reason"):
                reason = best["llm_reason"]
            elif best["hard_violations"]:
                reason = f"Requires Engineering Review / MTO: {'; '.join(best['hard_violations'])}"
            elif best.get("unverified_clauses"):
                reason = f"Unverified in SKU Datasheet (Engineer check required): {', '.join(best['unverified_clauses'])}"
            elif best["soft_deviations"]:
                reason = f"Closest SKU with minor deviation: {'; '.join(best['soft_deviations'])}"
            else:
                reason = f"Full parametric & semantic compliance with {best['description']}"

            results.append({
                "line_no": line_no,
                "rfp_item_name": desc,
                "selected_sku": best["sku_id"],
                "matched_description": best["description"],
                "quantity": qty_val,
                "confidence": best["confidence"],
                "disposition": best["disposition"],
                "citation": str(item.get("citation") or "BOQ"),
                "reason": reason,
                "unverified_clauses": best.get("unverified_clauses") or [],
                "critic_verdict": critic_verdict,
                "critic_finding": critic_finding,
                "compliance_matrix": best["compliance_matrix"],
                "alternatives": [
                    {
                        "sku_id": c["sku_id"],
                        "description": c["description"],
                        "unit_price": c["unit_price"],
                        "confidence": c["confidence"],
                    }
                    for c in top_candidates[:4]
                ],
            })

        return results

    def analyze_specs(self, rfp_snippet: str, feedback: str = "") -> str:
        """Backwards-compatible JSON string interface."""
        import json
        return json.dumps(self.analyze_specs_structured(rfp_snippet, feedback=feedback))
