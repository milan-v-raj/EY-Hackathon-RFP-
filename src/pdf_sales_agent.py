# src/pdf_sales_agent.py — Structured Tender Metadata, PQR & Line-Item BOQ Extractor
import json
import logging
import os
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from langchain_core.prompts import PromptTemplate
from langchain_groq import ChatGroq

from src.config import LLM_MODEL, LLM_TEMPERATURE, PDF_TEXT_LIMIT
from src.document_parser import TenderDocumentParser, deduplicate_boq_items, normalize_quantity_and_unit
from src.utils.json_utils import extract_json
from src.utils.retry import invoke_with_retry
from src.verification_engine import verify_boq_integrity

load_dotenv()
logger = logging.getLogger(__name__)


class LocalPDFSalesAgent:
    """
    Parses PDFs, Excel BOQs (.xlsx), Word specs (.docx), or multi-file tender ZIP bundles
    using TenderDocumentParser, preserves table grids & page citations, and extracts
    typed BOQ line items, PQR eligibility criteria, testing requirements, and commercial terms.
    """

    def __init__(self, file_path: str):
        load_dotenv(override=True)
        self.file_path = file_path
        if "GROQ_API_KEY" not in os.environ:
            raise ValueError("GROQ_API_KEY not found in environment")
        self.llm = ChatGroq(model=LLM_MODEL, temperature=LLM_TEMPERATURE)
        self.parser = TenderDocumentParser()

    def extract_rfp_data(self) -> dict[str, Any]:
        logger.info("Document Agent: parsing '%s'", self.file_path)
        parsed = self.parser.parse(self.file_path)
        if "error" in parsed:
            return {"error": parsed["error"]}

        header_text = parsed.get("header_text", "")[:12000]
        boq_text = parsed.get("boq_text", "")[:12000]
        tech_text = parsed.get("tech_text", "")[:8000]
        comm_text = parsed.get("comm_text", "")[:6000]
        grid_boq_items = parsed.get("boq_items", [])

        grid_hint = ""
        if grid_boq_items:
            grid_hint = "DETERMINISTIC TABLE-EXTRACTED BOQ ROWS (preserve exact quantities & units):\n" + "\n".join(
                f"- Line {it['line_no']}: {it['description']} | Qty: {it['quantity'] or 'Rate Contract'} {it['unit']} [{it['citation']}]"
                for it in grid_boq_items[:40]
            )

        prompt = PromptTemplate(
            template="""You are a Senior Tender Engineering Analyst for an industrial electrical cable manufacturer.
Extract structured tender metadata, eligibility (PQR), and EVERY distinct cable/wire BOQ line item from the document sections below.
Note every [Source: ... | Page N] tag for citations. If a CORRIGENDUM section is present, its amended quantities/deadlines override earlier text.

HEADER & ELIGIBILITY SECTION:
{header_text}

{grid_hint}

BILL OF QUANTITIES / SCHEDULE SECTION:
{boq_text}

TECHNICAL SPECIFICATION / GTP SECTION:
{tech_text}

TESTING & COMMERCIAL SECTION:
{comm_text}

Return ONLY valid JSON matching this exact structure (no markdown fences, no prose):
{{
  "tender_ref_no": "official tender/NIT reference number or empty string",
  "title": "full tender title",
  "authority": "issuing organisation / PSU / utility name",
  "deadline": "YYYY-MM-DD (or 'Unknown' if not stated)",
  "pqr_summary": "concise summary of EMD, BIS/ISI license, CPRI/ERDA type-test, or turnover eligibility",
  "testing_summary": "all routine, acceptance, flammability (IS 10810), spark, resistance, TPI, or type tests required",
  "commercial_summary": "delivery timeline, payment terms, FOR/freight, warranty, PBG, price variation clause",
  "boq_items": [
    {{
      "line_no": "1",
      "description": "complete technical specification: voltage grade (kV/V), cores/pairs, conductor cross-section (sq.mm/AWG), conductor metal (Copper/Aluminium), insulation (XLPE/PVC/FR/FRLS/PE/PTFE), armouring (SWA/GSF/AWA/Unarmoured), outer sheath, governing IS/IEC standard",
      "quantity": 5000,
      "unit": "m",
      "citation": "Page X"
    }}
  ]
}}

RULES:
1. Extract ONLY electrical/instrumentation/control/LAN/solar cable & wire items. Skip transformers, switchgear, isolators, civil works.
2. Keep distinct BOQ line items separate even if they have similar specs — NEVER merge two BOQ rows into one.
3. Convert km to meters (e.g. 5 km -> quantity: 5000, unit: "m"). If quantity is unstated or a rate contract, set quantity to null.
""",
            input_variables=["header_text", "grid_hint", "boq_text", "tech_text", "comm_text"],
        )

        chain = prompt | self.llm
        try:
            response = invoke_with_retry(
                chain,
                {
                    "header_text": header_text,
                    "grid_hint": grid_hint,
                    "boq_text": boq_text or "(No separate BOQ table pages detected — check Header/Tech sections)",
                    "tech_text": tech_text[:6000],
                    "comm_text": comm_text[:4500],
                },
            )
            extracted = extract_json(response.content)
            if not isinstance(extracted, dict):
                raise ValueError("Expected JSON object from extraction prompt")
        except Exception as e:
            err_str = str(e)
            logger.error("Document Agent LLM extraction failed: %s", err_str)
            llm_warn = None
            if any(k in err_str.lower() for k in ("401", "expired_api_key", "invalid_api_key", "invalid api key")):
                llm_warn = "GROQ_API_KEY in .env is expired or invalid (HTTP 401). Extracted BOQ tables deterministically — update GROQ_API_KEY in .env for AI prose synthesis."
            if not grid_boq_items:
                # Fallback regex scan over BOQ/header text for cable lines when LLM key is expired
                import re
                from src.document_parser import CABLE_LINE_PATTERN
                fallback_rows = []
                for ln in (boq_text + "\n" + header_text).splitlines():
                    s_ln = ln.strip(" |-")
                    if 18 <= len(s_ln) <= 220 and CABLE_LINE_PATTERN.search(s_ln):
                        fallback_rows.append({
                            "line_no": str(len(fallback_rows) + 1),
                            "description": s_ln,
                            "quantity": None,
                            "unit": "m",
                            "citation": "Heuristic Scan",
                        })
                    if len(fallback_rows) >= 12:
                        break
                if not fallback_rows:
                    return {"error": llm_warn or f"Document extraction failed: {e}"}
                grid_boq_items = fallback_rows
            extracted = {
                "title": Path(self.file_path).stem.replace("_", " "),
                "authority": "Extracted via Layout Table Parser",
                "deadline": "Unknown",
                "testing_summary": comm_text[:1500],
                "commercial_summary": comm_text[1500:3000],
                "boq_items": grid_boq_items,
                "_llm_warning": llm_warn,
            }

        # Normalize deadline
        deadline = str(extracted.get("deadline") or "").strip()
        if not deadline or "unknown" in deadline.lower() or len(deadline) < 7:
            deadline = (datetime.now() + timedelta(days=30)).strftime("%Y-%m-%d")

        # Merge/validate extracted boq_items
        raw_items = extracted.get("boq_items") or grid_boq_items or []
        clean_items: list[dict[str, Any]] = []
        for idx, item in enumerate(raw_items, start=1):
            if not isinstance(item, dict):
                clean_items.append({
                    "line_no": str(idx),
                    "description": str(item),
                    "quantity": None,
                    "unit": "m",
                    "citation": "Document",
                })
                continue
            desc = str(item.get("description") or item.get("rfp_item_name") or "").strip()
            if not desc:
                continue
            raw_q = item.get("quantity")
            raw_u = str(item.get("unit") or "m")
            if isinstance(raw_q, (int, float)) and raw_q > 0:
                qty_val = int(round(raw_q * 1000)) if raw_u.lower() == "km" else int(round(raw_q))
            elif raw_q is None:
                qty_val = None
            else:
                qty_val, _ = normalize_quantity_and_unit(str(raw_q), raw_u)

            clean_items.append({
                "line_no": str(item.get("line_no") or idx),
                "description": desc,
                "quantity": qty_val,
                "unit": "m",
                "citation": str(item.get("citation") or "Extracted"),
            })

        clean_items = deduplicate_boq_items(clean_items)

        # Run BOQ Completeness, Sequence Gap, Checksum & Verbatim Grounding Verifier
        source_corpus = "\n".join([header_text, boq_text, tech_text, comm_text])
        boq_verification = verify_boq_integrity(
            boq_items=clean_items,
            source_text=source_corpus,
            grid_items=grid_boq_items,
            excluded_rows=parsed.get("excluded_rows") or [],
            stated_total_m=parsed.get("stated_total_m"),
            coverage_stats=parsed.get("coverage_stats") or {"pages_total": parsed.get("page_count", 1)},
        )

        # Build rich, lossless raw_text for downstream agents & UI display
        summary_lines = []
        for it in clean_items:
            qty_disp = f"{it['quantity']:,} m" if it["quantity"] else "Rate Contract"
            summary_lines.append(
                f"Item {it['line_no']} [{it['citation']}]: {it['description']} | Quantity: {qty_disp}"
            )
        testing_summary = str(extracted.get("testing_summary") or "").strip()
        commercial_summary = str(extracted.get("commercial_summary") or "").strip()
        pqr_summary = str(extracted.get("pqr_summary") or "").strip()

        sections = []
        if parsed.get("corrigendum_notes"):
            sections.append(f"CORRIGENDUM AMENDMENTS:\n{parsed['corrigendum_notes']}")
        if summary_lines:
            sections.append("SCHEDULE OF CABLE REQUIREMENTS (BOQ):\n" + "\n".join(summary_lines))
        elif header_text:
            sections.append(header_text[:4000])
        if testing_summary:
            sections.append(f"TESTING & INSPECTION REQUIREMENTS:\n{testing_summary}")
        if commercial_summary:
            sections.append(f"COMMERCIAL & DELIVERY TERMS:\n{commercial_summary}")
        if pqr_summary:
            sections.append(f"ELIGIBILITY / PQR:\n{pqr_summary}")

        rfp_id = f"RFP_{int(time.time())}_{Path(self.file_path).stem[:12]}"
        rfp_data = {
            "rfp_id": rfp_id,
            "tender_ref_no": str(extracted.get("tender_ref_no") or ""),
            "title": str(extracted.get("title") or Path(self.file_path).stem),
            "authority": str(extracted.get("authority") or "Government / PSU Authority"),
            "deadline": deadline,
            "source_url": f"Local File: {', '.join(parsed.get('source_files', [Path(self.file_path).name]))}",
            "page_count": parsed.get("page_count", 1),
            "boq_items": clean_items,
            "excluded_rows": parsed.get("excluded_rows") or [],
            "boq_verification": boq_verification,
            "pqr_summary": pqr_summary,
            "testing_summary": testing_summary,
            "commercial_summary": commercial_summary,
            "corrigendum_notes": parsed.get("corrigendum_notes", ""),
            "ocr_warning": parsed.get("ocr_warning"),
            "llm_warning": extracted.get("_llm_warning"),
            "raw_text": "\n\n".join(sections),
        }

        logger.info(
            "Document extraction complete: '%s' (%d BOQ items across %d pages)",
            rfp_data["title"][:60],
            len(clean_items),
            rfp_data["page_count"],
        )

        # Ingest pre-parsed sections in background (no duplicate 130-page PDF re-parse!)
        try:
            from src.ingest_service import ingest_pdf_to_tenders_db
            ingest_pdf_to_tenders_db(self.file_path, rfp_id=rfp_id, blocking=False, parsed_data=parsed)
        except Exception as e:
            logger.debug("Tender vector ingest skipped: %s", e)

        return rfp_data


if __name__ == "__main__":
    import sys
    path = sys.argv[1] if len(sys.argv) > 1 else ""
    if path and Path(path).exists():
        agent = LocalPDFSalesAgent(path)
        print(json.dumps(agent.extract_rfp_data(), indent=2))
    else:
        print("Usage: python -m src.pdf_sales_agent <path_to_pdf_xlsx_docx_or_zip>")
