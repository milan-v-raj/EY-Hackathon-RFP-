# src/document_parser.py — Multi-Format Layout-Aware Tender & Bundle Parser (.pdf, .xlsx, .docx, .zip)
import logging
import re
import zipfile
from pathlib import Path
from typing import Any

import openpyxl
import pdfplumber
from pypdf import PdfReader

from src.config import BOQ_SEARCH_PAGES, DOWNLOADS_PATH, PDF_MAX_PAGES, PDF_TEXT_LIMIT

logger = logging.getLogger(__name__)

BOQ_KEYWORDS = (
    "bill of quantities", "boq", "schedule of quantities", "schedule of requirement",
    "schedule of material", "schedule of work", "price schedule", "item description",
    "quantity", "qty", "meters", "metres", "km", "rm", "running metre", "rate contract",
)

TECH_GTP_KEYWORDS = (
    "guaranteed technical particulars", "gtp", "technical specification", "is 7098",
    "is:7098", "is 1554", "is:1554", "is 694", "is:694", "iec 60502", "iec 60840",
    "xlpe", "armoured", "conductor", "insulation", "outer sheath", "frls", "lszh",
    "sq.mm", "sqmm", "voltage grade", "short circuit",
)

TESTING_COMM_KEYWORDS = (
    "acceptance test", "routine test", "type test", "spark test", "is 10810", "is:10810",
    "flammability", "conductor resistance", "third party inspection", "tpi", "cpri",
    "erda", "emd", "earnest money", "delivery", "warranty", "payment terms",
    "liquidated damages", "performance bank guarantee", "pbg",
)

CABLE_LINE_PATTERN = re.compile(
    r"\b(cables?|wires?|xlpe|frls|lszh|a2xwy|a2xfy|a2xway|2xwy|2xfy|cat\s*6a?|ptfe)\b",
    re.IGNORECASE,
)

# Real purchasable cable BOQ lines carry at least one electrical/dimensional rating
CABLE_SPEC_RATING_PATTERN = re.compile(
    r"(\b\d+(?:\.\d+)?\s*kv\b|\b(?:1100|650/1100|450/750|300/500|600)\s*v\b|"
    r"\b\d+(?:\.\d+)?\s*(?:sq\.?\s*mm|sqmm|mm2|mm²)\b|\b\d+\s*awg\b|"
    r"\b\d+(?:\.5)?\s*(?:c|core|cores|p|pair|pairs)\b|\b(a?2x[wf]a?y|cat\s*6a?|ptfe)\b)",
    re.IGNORECASE,
)

NON_BOQ_NOISE_MARKERS = (
    "annexure", "appendix", "checklist", "sample submission", "manufacturer authorization",
    "product catalogue", "quality assurance plan", "general arrangement drawing",
    "cross sectional drawing", "de-rating factor", "type test report", "applicable is",
    "maximum conductor temperature", "wires in each conductor", "conductor shape",
    "lay length", "lay direction", "guaranteed technical", "all drawings",
)


def classify_file_role(filename: str) -> str:
    lower = filename.lower()
    if any(k in lower for k in ("corrigendum", "amendment", "addendum", "errata")):
        return "CORRIGENDUM"
    if lower.endswith((".xlsx", ".xls", ".csv")) or "boq" in lower or "price" in lower:
        return "BOQ_SCHEDULE"
    if any(k in lower for k in ("spec", "gtp", "technical")):
        return "TECH_SPEC"
    return "NIT_NOTICE"


def _clean_cell(val: Any) -> str:
    if val is None:
        return ""
    s = re.sub(r"\s+", " ", str(val)).strip()
    return s


def _table_to_markdown(rows: list[list[Any]], max_rows: int = 80) -> str:
    cleaned_rows = []
    for r in rows[:max_rows]:
        if not r:
            continue
        cells = [_clean_cell(c) for c in r]
        if any(cells):
            cleaned_rows.append(cells)
    if len(cleaned_rows) < 2:
        return ""
    width = max(len(r) for r in cleaned_rows)
    norm = [r + [""] * (width - len(r)) for r in cleaned_rows]
    header = "| " + " | ".join(norm[0]) + " |"
    sep = "| " + " | ".join(["---"] * width) + " |"
    body = "\n".join("| " + " | ".join(row) + " |" for row in norm[1:])
    return f"{header}\n{sep}\n{body}"


def _extract_boq_rows_from_grid(
    rows: list[list[Any]],
    source_name: str,
    location_tag: str,
    excluded_collector: list[dict[str, Any]] | None = None,
    totals_collector: list[int] | None = None,
) -> list[dict[str, Any]]:
    """Deterministically extract structured BOQ items + capture excluded rows & stated total quantities."""
    items: list[dict[str, Any]] = []
    header_idx = -1
    desc_col = -1
    qty_col = -1
    unit_col = -1
    sl_col = -1

    for idx, row in enumerate(rows[:25]):
        cells = [_clean_cell(c).lower() for c in (row or [])]
        if not any(cells):
            continue
        has_desc = any(
            any(k in c for k in ("description", "particulars", "item", "specification", "nomenclature"))
            for c in cells
        )
        has_qty = any(any(k in c for k in ("qty", "quantity", "reqd", "total")) for c in cells)
        if has_desc and (has_qty or len(cells) >= 3):
            header_idx = idx
            for c_i, c in enumerate(cells):
                if sl_col == -1 and any(k in c for k in ("sl", "sr", "s.no", "item no", "line")):
                    sl_col = c_i
                elif desc_col == -1 and any(
                    k in c for k in ("description", "particulars", "specification", "nomenclature", "item")
                ):
                    desc_col = c_i
                elif qty_col == -1 and any(k in c for k in ("qty", "quantity", "reqd")):
                    qty_col = c_i
                elif unit_col == -1 and any(k in c for k in ("unit", "uom")):
                    unit_col = c_i
            break

    if header_idx == -1 or desc_col == -1:
        return items

    for r_idx, row in enumerate(rows[header_idx + 1 :], start=1):
        if not row or desc_col >= len(row):
            continue
        desc = _clean_cell(row[desc_col])
        desc_lower = desc.lower()
        if len(desc) < 4:
            continue

        raw_qty = _clean_cell(row[qty_col]) if (0 <= qty_col < len(row)) else ""
        unit = _clean_cell(row[unit_col]) if (0 <= unit_col < len(row)) else ""
        line_no = _clean_cell(row[sl_col]) if (0 <= sl_col < len(row)) else str(r_idx)

        # Capture explicit Grand Total / Total row quantity for checksum reconciliation!
        if re.match(r"^(grand\s*total|total(?:\s+quantity|\s+length)?|sub\s*total)\b", desc_lower):
            tot_q, _ = normalize_quantity_and_unit(raw_qty, unit)
            if tot_q and totals_collector is not None:
                totals_collector.append(tot_q)
            continue

        if len(desc) < 10:
            continue

        # Reject document checklists, annexure indices, and GTP parameter labels (recorded in excluded_collector!)
        matched_noise = next((noise for noise in NON_BOQ_NOISE_MARKERS if noise in desc_lower), None)
        if matched_noise:
            if excluded_collector is not None and len(excluded_collector) < 40:
                excluded_collector.append({
                    "line_no": line_no,
                    "description": desc[:140],
                    "reason": f"Checklist / Annexure / GTP metadata ('{matched_noise}')",
                    "citation": f"{source_name} ({location_tag})",
                })
            continue

        # Skip non-cable switchgear / civil rows
        matched_switchgear = next(
            (skip for skip in ("transformer", "circuit breaker", "isolator", "civil work", "excavation") if skip in desc_lower),
            None,
        )
        if matched_switchgear and not re.search(r"\b(cable|wire)\b", desc_lower):
            if excluded_collector is not None and len(excluded_collector) < 40:
                excluded_collector.append({
                    "line_no": line_no,
                    "description": desc[:140],
                    "reason": f"Non-cable equipment/works ('{matched_switchgear}')",
                    "citation": f"{source_name} ({location_tag})",
                })
            continue

        # Must mention a cable/wire term (whole word) AND a real electrical/size rating
        if not CABLE_LINE_PATTERN.search(desc) or not CABLE_SPEC_RATING_PATTERN.search(desc):
            if excluded_collector is not None and len(excluded_collector) < 40 and len(desc) >= 14:
                excluded_collector.append({
                    "line_no": line_no,
                    "description": desc[:140],
                    "reason": "No quantitative cable electrical/dimensional spec rating",
                    "citation": f"{source_name} ({location_tag})",
                })
            continue

        qty_val, norm_unit = normalize_quantity_and_unit(raw_qty, unit)
        items.append({
            "line_no": line_no or str(len(items) + 1),
            "description": desc,
            "quantity": qty_val,
            "unit": norm_unit,
            "citation": f"{source_name} ({location_tag})",
        })

    return items


def deduplicate_boq_items(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """
    Collapse repeated mentions of the exact same cable item across NIT Scope-of-Supply,
    Price Schedule, and Technical Schedule pages (preferring the row with explicit quantity).
    """
    from src.spec_engine import parse_cable_requirement

    best_by_sig: dict[tuple, dict[str, Any]] = {}
    ordered_keys: list[tuple] = []

    for it in items:
        spec = parse_cable_requirement(it.get("description", ""))
        sig = (
            spec.get("voltage_kv"),
            spec.get("formation_type"),
            spec.get("cores"),
            spec.get("cross_section_sqmm"),
            spec.get("conductor_material"),
            it.get("quantity"),
        )
        # Also collapse a Rate-Contract summary mention if a quantitative BOQ row exists for the same spec
        base_sig = sig[:5]
        existing_quant = next(
            (k for k in ordered_keys if k[:5] == base_sig and k[5] is not None),
            None,
        )
        if it.get("quantity") is None and existing_quant is not None:
            continue
        if it.get("quantity") is not None:
            # Remove earlier rate-contract-only duplicate of the same cable spec
            rc_key = (*base_sig, None)
            if rc_key in best_by_sig:
                del best_by_sig[rc_key]
                ordered_keys.remove(rc_key)

        if sig not in best_by_sig:
            best_by_sig[sig] = it
            ordered_keys.append(sig)
        elif len(it.get("description", "")) > len(best_by_sig[sig].get("description", "")):
            best_by_sig[sig] = it

    return [best_by_sig[k] for k in ordered_keys]


def normalize_quantity_and_unit(raw_qty: str, raw_unit: str = "") -> tuple[int | None, str]:
    combined = f"{raw_qty} {raw_unit}".strip().lower()
    if not raw_qty or any(k in combined for k in ("rate contract", "as per boq", "rc")):
        return None, "m"
    m = re.search(r"([\d,]+(?:\.\d+)?)", raw_qty.replace(",", ""))
    if not m:
        return None, "m"
    val = float(m.group(1))
    if val <= 0:
        return None, "m"
    if re.search(r"\b(km|kilometer|kilometre)\b", combined):
        return max(1, int(round(val * 1000))), "m"
    if re.search(r"\b(coils?)\b", combined):
        return max(1, int(round(val * 90))), "m"
    return max(1, int(round(val))), "m"


class TenderDocumentParser:
    """
    Layout-aware multi-format tender parser supporting:
      - PDF (.pdf) with pdfplumber geometric table reconstruction + page citations
      - Excel BOQ schedules (.xlsx) via openpyxl (GePNIC / CPPP price schedules)
      - Word specifications (.docx) via python-docx paragraphs & tables
      - Tender bundles (.zip) unpacking NIT + BOQ + Tech Spec + Corrigendum
    """

    def parse(self, file_path: str) -> dict[str, Any]:
        p = Path(file_path)
        if not p.exists():
            return {"error": f"File not found: {file_path}"}

        suffix = p.suffix.lower()
        if suffix == ".zip":
            return self._parse_zip_bundle(p)
        if suffix in (".xlsx", ".xlsm"):
            return self._parse_excel(p)
        if suffix == ".docx":
            return self._parse_docx(p)
        return self._parse_pdf(p)

    # ── ZIP Bundle ────────────────────────────────────────────────────────────

    def _parse_zip_bundle(self, zip_path: Path) -> dict[str, Any]:
        extract_dir = Path(DOWNLOADS_PATH) / f"bundle_{zip_path.stem}"
        extract_dir.mkdir(parents=True, exist_ok=True)
        extracted_files: list[Path] = []

        with zipfile.ZipFile(zip_path, "r") as zf:
            for member in zf.infolist():
                if member.is_dir():
                    continue
                safe_name = Path(member.filename).name
                if safe_name.startswith(".") or safe_name.startswith("~"):
                    continue
                if Path(safe_name).suffix.lower() not in (".pdf", ".xlsx", ".xlsm", ".docx"):
                    continue
                target = extract_dir / safe_name
                with zf.open(member) as src, open(target, "wb") as dst:
                    dst.write(src.read())
                extracted_files.append(target)

        if not extracted_files:
            return {"error": "ZIP bundle contained no supported tender documents (.pdf, .xlsx, .docx)"}

        # Order: CORRIGENDUM first (highest priority), then BOQ_SCHEDULE, NIT_NOTICE, TECH_SPEC
        role_order = {"CORRIGENDUM": 0, "BOQ_SCHEDULE": 1, "NIT_NOTICE": 2, "TECH_SPEC": 3}
        extracted_files.sort(key=lambda f: role_order.get(classify_file_role(f.name), 4))

        merged_headers = []
        merged_boq_md = []
        merged_tech_md = []
        merged_comm_md = []
        corrigendum_notes = []
        all_boq_items: list[dict[str, Any]] = []
        all_excluded: list[dict[str, Any]] = []
        stated_totals: list[int] = []
        total_pages = 0
        total_tables = 0
        total_unreadable = 0
        ocr_warnings = []

        for f in extracted_files:
            role = classify_file_role(f.name)
            sub = self.parse(str(f))
            if "error" in sub:
                continue
            total_pages += sub.get("page_count", 1)
            cov = sub.get("coverage_stats") or {}
            total_tables += int(cov.get("tables_parsed") or 0)
            total_unreadable += int(cov.get("unreadable_scanned_pages") or 0)
            if role == "CORRIGENDUM":
                corrigendum_notes.append(
                    f"[CORRIGENDUM: {f.name}]\n{sub.get('header_text', '')[:3000]}"
                )
            if sub.get("header_text"):
                merged_headers.append(f"=== FILE: {f.name} ({role}) ===\n{sub['header_text']}")
            if sub.get("boq_text"):
                merged_boq_md.append(f"=== BOQ ({f.name}) ===\n{sub['boq_text']}")
            if sub.get("tech_text"):
                merged_tech_md.append(f"=== TECH SPEC ({f.name}) ===\n{sub['tech_text']}")
            if sub.get("comm_text"):
                merged_comm_md.append(f"=== TESTING & COMMERCIAL ({f.name}) ===\n{sub['comm_text']}")
            all_boq_items.extend(sub.get("boq_items", []))
            all_excluded.extend(sub.get("excluded_rows", []))
            if sub.get("stated_total_m"):
                stated_totals.append(int(sub["stated_total_m"]))
            if sub.get("ocr_warning"):
                ocr_warnings.append(f"{f.name}: {sub['ocr_warning']}")

        return {
            "source_files": [f.name for f in extracted_files],
            "page_count": total_pages,
            "header_text": "\n\n".join(corrigendum_notes + merged_headers)[:PDF_TEXT_LIMIT],
            "boq_text": "\n\n".join(merged_boq_md)[:PDF_TEXT_LIMIT],
            "tech_text": "\n\n".join(merged_tech_md)[:PDF_TEXT_LIMIT],
            "comm_text": "\n\n".join(merged_comm_md)[:10000],
            "boq_items": all_boq_items,
            "excluded_rows": all_excluded[:40],
            "stated_total_m": stated_totals[-1] if stated_totals else None,
            "coverage_stats": {
                "pages_total": total_pages,
                "pages_read": total_pages,
                "unreadable_scanned_pages": total_unreadable,
                "tables_parsed": total_tables,
            },
            "corrigendum_notes": "\n".join(corrigendum_notes),
            "ocr_warning": "; ".join(ocr_warnings) if ocr_warnings else None,
        }

    # ── Excel BOQ (.xlsx) ─────────────────────────────────────────────────────

    def _parse_excel(self, xlsx_path: Path) -> dict[str, Any]:
        wb = openpyxl.load_workbook(xlsx_path, data_only=True)
        boq_items: list[dict[str, Any]] = []
        excluded_rows: list[dict[str, Any]] = []
        stated_totals: list[int] = []
        md_tables: list[str] = []
        header_lines: list[str] = []

        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            rows = [list(r) for r in ws.iter_rows(values_only=True)]
            if not rows:
                continue
            for r in rows[:12]:
                line = " ".join(_clean_cell(c) for c in r if c is not None).strip()
                if line:
                    header_lines.append(line)

            extracted = _extract_boq_rows_from_grid(
                rows, xlsx_path.name, f"Sheet '{sheet_name}'",
                excluded_collector=excluded_rows, totals_collector=stated_totals,
            )
            boq_items.extend(extracted)
            md = _table_to_markdown(rows, max_rows=100)
            if md:
                md_tables.append(f"[Source: {xlsx_path.name} | Sheet: {sheet_name}]\n{md}")

        return {
            "source_files": [xlsx_path.name],
            "page_count": len(wb.sheetnames),
            "header_text": "\n".join(header_lines[:30])[:PDF_TEXT_LIMIT],
            "boq_text": "\n\n".join(md_tables)[:PDF_TEXT_LIMIT],
            "tech_text": "",
            "comm_text": "",
            "boq_items": boq_items,
            "excluded_rows": excluded_rows[:40],
            "stated_total_m": stated_totals[-1] if stated_totals else None,
            "coverage_stats": {
                "pages_total": len(wb.sheetnames),
                "pages_read": len(wb.sheetnames),
                "unreadable_scanned_pages": 0,
                "tables_parsed": len(md_tables),
            },
            "corrigendum_notes": "",
            "ocr_warning": None,
        }

    # ── Word Spec (.docx) ─────────────────────────────────────────────────────

    def _parse_docx(self, docx_path: Path) -> dict[str, Any]:
        from docx import Document

        doc = Document(str(docx_path))
        paras = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
        boq_items: list[dict[str, Any]] = []
        tables_md: list[str] = []

        for t_idx, table in enumerate(doc.tables, start=1):
            grid = [[cell.text.strip() for cell in row.cells] for row in table.rows]
            boq_items.extend(_extract_boq_rows_from_grid(grid, docx_path.name, f"Table {t_idx}"))
            md = _table_to_markdown(grid)
            if md:
                tables_md.append(f"[Source: {docx_path.name} | Table {t_idx}]\n{md}")

        full_text = "\n".join(paras)
        return {
            "source_files": [docx_path.name],
            "page_count": max(1, len(paras) // 35),
            "header_text": full_text[:PDF_TEXT_LIMIT],
            "boq_text": "\n\n".join(tables_md)[:PDF_TEXT_LIMIT],
            "tech_text": full_text[:PDF_TEXT_LIMIT],
            "comm_text": full_text[-8000:],
            "boq_items": boq_items,
            "corrigendum_notes": "",
            "ocr_warning": None,
        }

    # ── Layout & Table-Aware PDF (.pdf) ───────────────────────────────────────

    def _parse_pdf(self, pdf_path: Path) -> dict[str, Any]:
        """
        Two-stage high-speed layout-aware PDF parser:
          Stage 1 (~0.5s): Fast pypdf scan over up to 400 pages to classify Header, BOQ,
                           GTP Tech Spec, and Testing/Commercial pages.
          Stage 2 (~2-4s): Targeted pdfplumber geometric table grid extraction ONLY on
                           the top BOQ / Schedule / GTP pages (30x faster than scanning
                           130+ legal boilerplate pages with pdfplumber).
        """
        pages_records: list[dict[str, Any]] = []
        boq_items: list[dict[str, Any]] = []
        low_text_pages = 0

        try:
            reader = PdfReader(str(pdf_path))
            scan_limit = min(len(reader.pages), BOQ_SEARCH_PAGES)
            for idx in range(scan_limit):
                page_no = idx + 1
                txt = (reader.pages[idx].extract_text() or "").strip()
                if len(txt) < 35:
                    low_text_pages += 1
                lower = txt.lower()
                boq_score = sum(1 for k in BOQ_KEYWORDS if k in lower)
                if CABLE_SPEC_RATING_PATTERN.search(txt):
                    boq_score += 2
                tech_score = sum(1 for k in TECH_GTP_KEYWORDS if k in lower)
                comm_score = sum(1 for k in TESTING_COMM_KEYWORDS if k in lower)
                pages_records.append({
                    "page_no": page_no,
                    "raw_text": txt,
                    "content": f"[Source: {pdf_path.name} | Page {page_no}]\n{txt}",
                    "boq_score": boq_score,
                    "tech_score": tech_score,
                    "comm_score": comm_score,
                    "has_table": False,
                })
        except Exception as e:
            return {"error": f"Failed to read PDF: {e}"}

        if not pages_records:
            return {"error": "PDF contains zero readable pages"}

        total_pages = len(pages_records)

        # Pick top candidate pages for targeted pdfplumber geometric table extraction
        table_target_pages = set(range(1, min(PDF_MAX_PAGES + 1, total_pages + 1)))
        top_boq_prelim = sorted(
            [p for p in pages_records if p["boq_score"] >= 2],
            key=lambda x: x["boq_score"],
            reverse=True,
        )[:16]
        for p in top_boq_prelim:
            table_target_pages.add(p["page_no"])
            if p["page_no"] + 1 <= total_pages:
                table_target_pages.add(p["page_no"] + 1)

        # Stage 2: Targeted pdfplumber table extraction on BOQ/Header/GTP pages only
        excluded_rows: list[dict[str, Any]] = []
        stated_totals: list[int] = []
        tables_parsed = 0
        try:
            with pdfplumber.open(str(pdf_path)) as pdf:
                for pno in sorted(table_target_pages):
                    if pno - 1 >= len(pdf.pages):
                        continue
                    page = pdf.pages[pno - 1]
                    table_mds = []
                    try:
                        tables = page.extract_tables() or []
                        for t_i, tbl in enumerate(tables, start=1):
                            if not tbl:
                                continue
                            tables_parsed += 1
                            boq_items.extend(
                                _extract_boq_rows_from_grid(
                                    tbl, pdf_path.name, f"Page {pno}",
                                    excluded_collector=excluded_rows, totals_collector=stated_totals,
                                )
                            )
                            md = _table_to_markdown(tbl)
                            if md:
                                table_mds.append(f"[Table {t_i} on Page {pno}]\n{md}")
                    except Exception as te:
                        logger.debug("Table extraction skipped on p.%d: %s", pno, te)

                    if table_mds:
                        rec = pages_records[pno - 1]
                        rec["has_table"] = True
                        rec["boq_score"] += 3
                        rec["content"] += "\n\n" + "\n\n".join(table_mds)
        except Exception as e:
            logger.debug("Targeted pdfplumber pass skipped (%s): %s", pdf_path.name, e)

        ocr_warning = None
        if low_text_pages > total_pages * 0.6:
            ocr_warning = (
                f"{low_text_pages}/{total_pages} pages appear to be scanned images with minimal embedded text."
            )

        # 1. Header & PQR pages
        header_pages = pages_records[:PDF_MAX_PAGES]
        header_text = "\n\n".join(p["content"] for p in header_pages)[:PDF_TEXT_LIMIT]

        # 2. Top BOQ / Schedule pages across the ENTIRE document (including continuation pages)
        boq_candidates = sorted(
            [p for p in pages_records if p["boq_score"] >= 2],
            key=lambda x: (x["boq_score"], x["has_table"]),
            reverse=True,
        )[:12]
        boq_page_nos = {p["page_no"] for p in boq_candidates}
        for pno in list(boq_page_nos):
            if pno + 1 <= total_pages:
                boq_page_nos.add(pno + 1)
        boq_selected = [p for p in pages_records if p["page_no"] in sorted(boq_page_nos)[:14]]
        boq_text = "\n\n".join(p["content"] for p in boq_selected)[:PDF_TEXT_LIMIT]

        # 3. Top Technical Specification / GTP pages
        tech_candidates = sorted(
            [p for p in pages_records if p["tech_score"] >= 2 and p["page_no"] not in boq_page_nos],
            key=lambda x: x["tech_score"],
            reverse=True,
        )[:10]
        tech_candidates.sort(key=lambda x: x["page_no"])
        tech_text = "\n\n".join(p["content"] for p in tech_candidates)[:PDF_TEXT_LIMIT]

        # 4. Top Testing / QAP / Commercial pages
        comm_candidates = sorted(
            [p for p in pages_records if p["comm_score"] >= 2],
            key=lambda x: x["comm_score"],
            reverse=True,
        )[:8]
        comm_candidates.sort(key=lambda x: x["page_no"])
        comm_text = "\n\n".join(p["content"] for p in comm_candidates)[:10000]

        return {
            "source_files": [pdf_path.name],
            "page_count": total_pages,
            "header_text": header_text,
            "boq_text": boq_text,
            "tech_text": tech_text,
            "comm_text": comm_text,
            "boq_items": deduplicate_boq_items(boq_items),
            "excluded_rows": excluded_rows[:40],
            "stated_total_m": stated_totals[-1] if stated_totals else None,
            "coverage_stats": {
                "pages_total": len(reader.pages),
                "pages_read": total_pages,
                "unreadable_scanned_pages": low_text_pages,
                "tables_parsed": tables_parsed,
            },
            "boq_pages": sorted(boq_page_nos),
            "corrigendum_notes": "",
            "ocr_warning": ocr_warning,
        }
