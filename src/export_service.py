# src/export_service.py — Enterprise Bid Package Exporter (.xlsx, .docx & Full Submission .zip)
import zipfile
from pathlib import Path
from typing import Any

import xlsxwriter
from docx import Document
from docx.shared import Inches, Pt, RGBColor
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from src.config import EXPORTS_PATH


def generate_excel_bid_package(job: dict[str, Any]) -> Path:
    """
    Generate a multi-sheet formatted Excel (.xlsx) bid workbook:
      - Sheet 1: Commercial Price BOQ (Per-Line Margins, Drums, Testing/Freight/Finance, GST, Landed Total)
      - Sheet 2: Clause-by-Clause GTP Technical Compliance & Deviation Matrix
    """
    job_id = job["job_id"]
    rfp = job.get("rfp_data") or {}
    quote = job.get("final_quote") or {}
    skus = job.get("selected_sku") or []

    out_path = Path(EXPORTS_PATH) / f"Bid_BOQ_GTP_{job_id[:8]}.xlsx"
    wb = xlsxwriter.Workbook(str(out_path))

    title_fmt = wb.add_format({"bold": True, "font_size": 14, "font_color": "#1E293B"})
    meta_fmt = wb.add_format({"font_size": 10, "font_color": "#475569"})
    hdr_fmt = wb.add_format({
        "bold": True, "bg_color": "#1E293B", "font_color": "#FFFFFF",
        "border": 1, "valign": "vcenter",
    })
    cell_fmt = wb.add_format({"border": 1, "text_wrap": True, "valign": "top"})
    curr_fmt = wb.add_format({"border": 1, "num_format": "₹#,##0.00", "valign": "top"})
    pct_fmt = wb.add_format({"border": 1, "num_format": "0.0%", "valign": "top"})
    int_fmt = wb.add_format({"border": 1, "num_format": "#,##0", "valign": "top"})
    tot_lbl_fmt = wb.add_format({"bold": True, "border": 1, "bg_color": "#F1F5F9"})
    tot_val_fmt = wb.add_format({
        "bold": True, "border": 1, "bg_color": "#EEF2FF",
        "num_format": "₹#,##0.00", "font_color": "#312E81",
    })

    # ── Sheet 1: Commercial Price BOQ ────────────────────────────────────────
    ws1 = wb.add_worksheet("Commercial Price BOQ")
    ws1.set_column("A:A", 8)
    ws1.set_column("B:B", 40)
    ws1.set_column("C:C", 22)
    ws1.set_column("D:D", 11)
    ws1.set_column("E:E", 13)
    ws1.set_column("F:F", 9)
    ws1.set_column("G:G", 15)
    ws1.set_column("H:H", 11)
    ws1.set_column("I:I", 18)

    ws1.write("A1", f"COMMERCIAL PRICE SCHEDULE — {rfp.get('title', 'Tender Bid')}", title_fmt)
    ws1.write("A2", f"Authority: {rfp.get('authority', 'N/A')} | Deadline: {rfp.get('deadline', 'N/A')} | Job ID: {job_id}", meta_fmt)

    headers = [
        "Line No", "Tender BOQ Description", "Offered SKU", "HSN / SAC",
        "Qty (m)", "Drums", "Base Rate (INR)", "Margin %", "Quoted Amount (INR)",
    ]
    ws1.set_row(3, 22)
    for col, h in enumerate(headers):
        ws1.write(3, col, h, hdr_fmt)

    row_idx = 4
    for item in quote.get("line_items", []):
        ws1.write(row_idx, 0, str(item.get("line_no", "")), cell_fmt)
        ws1.write(row_idx, 1, str(item.get("rfp_item_name") or item.get("description", "")), cell_fmt)
        ws1.write(row_idx, 2, str(item.get("sku_id", "")), cell_fmt)
        ws1.write(row_idx, 3, str(item.get("hsn_code", "8544")), cell_fmt)
        if item.get("is_rate_contract"):
            ws1.write(row_idx, 4, "Rate Contract", cell_fmt)
        else:
            ws1.write_number(row_idx, 4, int(item.get("quantity", 1)), int_fmt)
        ws1.write_number(row_idx, 5, int(item.get("drums", 0)), int_fmt)
        ws1.write_number(row_idx, 6, float(item.get("unit_price", 0.0)), curr_fmt)
        line_margin = float(item.get("margin_pct", quote.get("margin_pct", 22.0))) / 100.0
        ws1.write_number(row_idx, 7, line_margin, pct_fmt)
        ws1.write_number(row_idx, 8, float(item.get("quoted_subtotal", item.get("subtotal", 0.0))), curr_fmt)
        row_idx += 1

    for svc in quote.get("matched_services", []):
        ws1.write(row_idx, 0, "SVC", cell_fmt)
        ws1.write(row_idx, 1, str(svc.get("description", "")), cell_fmt)
        ws1.write(row_idx, 2, str(svc.get("service_id", "")), cell_fmt)
        ws1.write(row_idx, 3, "9983", cell_fmt)
        ws1.write_number(row_idx, 4, int(svc.get("quantity", 1)), int_fmt)
        ws1.write(row_idx, 5, "-", cell_fmt)
        ws1.write_number(row_idx, 6, float(svc.get("unit_cost", 0.0)), curr_fmt)
        ws1.write(row_idx, 7, "-", cell_fmt)
        ws1.write_number(row_idx, 8, float(svc.get("total_cost", 0.0)), curr_fmt)
        row_idx += 1

    row_idx += 1
    summary_rows = [
        ("Base Material & Testing/Packing Subtotal", float(quote.get("base_total", 0.0))),
        ("FOR Freight & Transit Insurance", float(quote.get("freight_cost", 0.0))),
        ("Working Capital Credit & EMD/PBG Finance Cost", float(quote.get("finance_cost", 0.0))),
        (f"Commercial Margin ({quote.get('margin_pct', 22.0)}% Blended)", float(quote.get("margin_amount", 0.0))),
        ("Total Ex-GST Bid Value", float(quote.get("final_total_price", 0.0))),
        (f"GST @ {quote.get('gst_rate_pct', 18.0)}% (HSN 8544)", float(quote.get("gst_amount", 0.0))),
        ("GRAND TOTAL (Landed Incl. GST)", float(quote.get("grand_total_incl_gst", quote.get("final_total_price", 0.0)))),
    ]
    for label, val in summary_rows:
        ws1.merge_range(row_idx, 0, row_idx, 7, label, tot_lbl_fmt)
        ws1.write_number(row_idx, 8, val, tot_val_fmt)
        row_idx += 1

    # ── Sheet 2: GTP Compliance & Deviation Matrix ───────────────────────────
    ws2 = wb.add_worksheet("GTP Compliance Matrix")
    ws2.set_column("A:A", 10)
    ws2.set_column("B:B", 34)
    ws2.set_column("C:C", 22)
    ws2.set_column("D:D", 20)
    ws2.set_column("E:E", 22)
    ws2.set_column("F:F", 22)
    ws2.set_column("G:G", 20)

    status_fmts = {
        "COMPLIANT": wb.add_format({"border": 1, "bold": True, "bg_color": "#DCFCE7", "font_color": "#166534"}),
        "SUPERIOR": wb.add_format({"border": 1, "bold": True, "bg_color": "#DBEAFE", "font_color": "#1E40AF"}),
        "MINOR_DEVIATION": wb.add_format({"border": 1, "bold": True, "bg_color": "#FEF3C7", "font_color": "#92400E"}),
        "UNVERIFIED_IN_DATASHEET": wb.add_format({"border": 1, "bold": True, "bg_color": "#F3E8FF", "font_color": "#6B21A8"}),
        "HARD_DEVIATION": wb.add_format({"border": 1, "bold": True, "bg_color": "#FEE2E2", "font_color": "#991B1B"}),
    }

    ws2.write("A1", "GUARANTEED TECHNICAL PARTICULARS (GTP) COMPLIANCE & DEVIATION MATRIX", title_fmt)
    gtp_headers = [
        "BOQ Line", "Tender Item", "Offered SKU", "Parameter",
        "Tender Requirement", "Offered Catalog Spec", "Compliance Status",
    ]
    ws2.set_row(2, 22)
    for col, h in enumerate(gtp_headers):
        ws2.write(2, col, h, hdr_fmt)

    r2 = 3
    for idx, sku_item in enumerate(skus, 1):
        matrix = sku_item.get("compliance_matrix") or []
        if not matrix:
            ws2.write(r2, 0, str(sku_item.get("line_no", idx)), cell_fmt)
            ws2.write(r2, 1, str(sku_item.get("rfp_item_name", "")), cell_fmt)
            ws2.write(r2, 2, str(sku_item.get("selected_sku", "")), cell_fmt)
            ws2.write(r2, 3, "Overall Disposition", cell_fmt)
            ws2.write(r2, 4, "As per BOQ", cell_fmt)
            ws2.write(r2, 5, str(sku_item.get("disposition", "")), cell_fmt)
            ws2.write(r2, 6, str(sku_item.get("disposition", "REVIEW")), cell_fmt)
            r2 += 1
            continue

        for m in matrix:
            st = m.get("status", "COMPLIANT")
            ws2.write(r2, 0, str(sku_item.get("line_no", idx)), cell_fmt)
            ws2.write(r2, 1, str(sku_item.get("rfp_item_name", "")), cell_fmt)
            ws2.write(r2, 2, str(sku_item.get("selected_sku", "")), cell_fmt)
            ws2.write(r2, 3, str(m.get("parameter", "")), cell_fmt)
            ws2.write(r2, 4, str(m.get("required", "")), cell_fmt)
            ws2.write(r2, 5, str(m.get("offered", "")), cell_fmt)
            ws2.write(r2, 6, st, status_fmts.get(st, cell_fmt))
            r2 += 1

    wb.close()
    return out_path


def generate_word_proposal(job: dict[str, Any]) -> Path:
    """Generate a formatted Microsoft Word (.docx) Techno-Commercial Bid Proposal."""
    job_id = job["job_id"]
    rfp = job.get("rfp_data") or {}
    quote = job.get("final_quote") or {}
    draft = job.get("draft_response") or ""

    out_path = Path(EXPORTS_PATH) / f"Techno_Commercial_Bid_{job_id[:8]}.docx"
    doc = Document()

    for section in doc.sections:
        section.top_margin = Inches(0.8)
        section.bottom_margin = Inches(0.8)
        section.left_margin = Inches(0.85)
        section.right_margin = Inches(0.85)

    h = doc.add_heading("TECHNO-COMMERCIAL BID PROPOSAL", level=0)
    for run in h.runs:
        run.font.color.rgb = RGBColor(0x1E, 0x29, 0x3B)

    meta_p = doc.add_paragraph()
    meta_p.add_run("Tender Title: ").bold = True
    meta_p.add_run(f"{rfp.get('title', 'N/A')}\n")
    meta_p.add_run("Issuing Authority: ").bold = True
    meta_p.add_run(f"{rfp.get('authority', 'N/A')}\n")
    meta_p.add_run("Submission Deadline: ").bold = True
    meta_p.add_run(f"{rfp.get('deadline', 'N/A')}\n")
    meta_p.add_run("Bid Reference ID: ").bold = True
    meta_p.add_run(job_id)

    doc.add_heading("Commercial Summary Table (INR)", level=1)
    line_items = quote.get("line_items", [])
    services = quote.get("matched_services", [])

    tbl = doc.add_table(rows=1, cols=6)
    tbl.style = "Table Grid"
    hdr_cells = tbl.rows[0].cells
    for idx, text in enumerate(["Line", "Description", "HSN/SAC", "Qty", "Unit Rate (₹)", "Amount (₹)"]):
        hdr_cells[idx].text = text
        for r in hdr_cells[idx].paragraphs[0].runs:
            r.bold = True
            r.font.size = Pt(9.5)

    for it in line_items:
        row_cells = tbl.add_row().cells
        row_cells[0].text = str(it.get("line_no", ""))
        row_cells[1].text = str(it.get("description", ""))
        row_cells[2].text = str(it.get("hsn_code", "8544"))
        row_cells[3].text = "Rate" if it.get("is_rate_contract") else f"{it.get('quantity', 1):,} m"
        row_cells[4].text = f"{it.get('quoted_unit_price', it.get('unit_price', 0)):,.2f}"
        row_cells[5].text = f"{it.get('quoted_subtotal', it.get('subtotal', 0)):,.2f}"

    for sv in services:
        row_cells = tbl.add_row().cells
        row_cells[0].text = "SVC"
        row_cells[1].text = str(sv.get("description", ""))
        row_cells[2].text = "9983"
        row_cells[3].text = str(sv.get("quantity", 1))
        row_cells[4].text = f"{sv.get('unit_cost', 0):,.2f}"
        row_cells[5].text = f"{sv.get('total_cost', 0):,.2f}"

    for lbl, val in [
        ("FOR Freight & Finance Charges", float(quote.get("freight_cost", 0.0)) + float(quote.get("finance_cost", 0.0))),
        ("Total Ex-GST Quote Value", quote.get("final_total_price", 0.0)),
        (f"GST @ {quote.get('gst_rate_pct', 18)}%", quote.get("gst_amount", 0.0)),
        ("GRAND TOTAL (Incl. GST)", quote.get("grand_total_incl_gst", quote.get("final_total_price", 0.0))),
    ]:
        rc = tbl.add_row().cells
        rc[1].text = lbl
        rc[5].text = f"₹{float(val):,.2f}"
        for r in rc[1].paragraphs[0].runs + rc[5].paragraphs[0].runs:
            r.bold = True

    doc.add_heading("Detailed Proposal Narrative", level=1)
    for line in draft.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("|") and stripped.endswith("|"):
            continue
        if stripped.startswith("### "):
            doc.add_heading(stripped[4:], level=3)
        elif stripped.startswith("## "):
            doc.add_heading(stripped[3:], level=2)
        elif stripped.startswith("# "):
            doc.add_heading(stripped[2:], level=1)
        elif stripped.startswith(("- ", "* ")):
            doc.add_paragraph(stripped[2:], style="List Bullet")
        else:
            doc.add_paragraph(stripped.replace("**", ""))

    doc.save(str(out_path))
    return out_path


def _render_pqr_pdf(job_id: str, rfp: dict[str, Any], pqr: dict[str, Any]) -> Path:
    out = Path(EXPORTS_PATH) / f"PQR_Scorecard_{job_id[:8]}.pdf"
    doc = SimpleDocTemplate(str(out), pagesize=A4)
    styles = getSampleStyleSheet()
    story = [
        Paragraph("PRE-QUALIFICATION REQUIREMENT (PQR) COMPLIANCE SCORECARD", styles["Title"]),
        Spacer(1, 8),
        Paragraph(f"<b>Tender:</b> {rfp.get('title', 'N/A')}", styles["Normal"]),
        Paragraph(f"<b>Authority:</b> {rfp.get('authority', 'N/A')}", styles["Normal"]),
        Paragraph(f"<b>Manufacturer:</b> {pqr.get('company_name', 'N/A')}", styles["Normal"]),
        Paragraph(f"<b>Go / No-Go Verdict:</b> {pqr.get('decision', 'GO')} (Score: {pqr.get('score', 100)}/100)", styles["Heading3"]),
        Paragraph(str(pqr.get("recommendation", "")), styles["Normal"]),
        Spacer(1, 12),
    ]

    data = [["Criterion", "Tender Requirement", "Company Status", "Result"]]
    for ch in pqr.get("checks") or []:
        data.append([
            Paragraph(str(ch.get("criterion", "")), styles["BodyText"]),
            Paragraph(str(ch.get("required", "")), styles["BodyText"]),
            Paragraph(str(ch.get("company_status", "")), styles["BodyText"]),
            str(ch.get("status", "PASS")),
        ])

    tbl = Table(data, colWidths=[135, 135, 155, 55])
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E293B")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("FONTSIZE", (0, 0), (-1, -1), 8.5),
    ]))
    story.append(tbl)
    doc.build(story)
    return out


def _render_certificate_dossier_pdf(cert: dict[str, Any], out_path: Path) -> Path:
    doc = SimpleDocTemplate(str(out_path), pagesize=A4)
    styles = getSampleStyleSheet()
    story = [
        Paragraph("STATUTORY COMPLIANCE CERTIFICATE DOSSIER", styles["Title"]),
        Spacer(1, 14),
        Paragraph(f"<b>Certificate Type:</b> {cert.get('cert_type', '')}", styles["Normal"]),
        Paragraph(f"<b>Governing Standard:</b> {cert.get('standard_code', '')}", styles["Normal"]),
        Paragraph(f"<b>Title:</b> {cert.get('title', '')}", styles["Normal"]),
        Paragraph(f"<b>Certificate / License No.:</b> {cert.get('certificate_no', '')}", styles["Normal"]),
        Paragraph(f"<b>Issuing Body:</b> {cert.get('issuing_body', '')}", styles["Normal"]),
        Paragraph(f"<b>Qualified Max Voltage:</b> {cert.get('max_voltage_kv', 1.1)} kV", styles["Normal"]),
        Paragraph(f"<b>Valid From:</b> {cert.get('valid_from', 'N/A')}  |  <b>Valid Until:</b> {cert.get('valid_until', 'N/A')}", styles["Normal"]),
        Spacer(1, 16),
        Paragraph(
            "Note: This verified dossier sheet was automatically assembled from the manufacturer's "
            "Certificate Vault. Upload scanned original PDF certificates in the Vault to replace this summary sheet.",
            styles["Italic"],
        ),
    ]
    doc.build(story)
    return out_path


def generate_submission_zip(job: dict[str, Any]) -> Path:
    """
    Assemble a complete portal-ready Techno-Commercial Submission ZIP containing:
      1. Formatted Excel BOQ + GTP Compliance Matrix (.xlsx)
      2. Formatted Word Techno-Commercial Bid Proposal (.docx)
      3. PQR Eligibility Scorecard PDF
      4. Every matched active BIS / CPRI / ISO / RDSO certificate PDF from the Certificate Vault
    """
    job_id = job["job_id"]
    rfp = job.get("rfp_data") or {}
    pqr = job.get("pqr_report") or {}

    from src.bidding_tools import export_prebid_queries_xlsx, generate_prebid_queries

    xlsx_path = generate_excel_bid_package(job)
    docx_path = generate_word_proposal(job)
    pqr_pdf = _render_pqr_pdf(job_id, rfp, pqr)
    prebid_queries = generate_prebid_queries(rfp, job.get("selected_sku") or [], pqr)
    prebid_xlsx = export_prebid_queries_xlsx(job_id, rfp, prebid_queries)

    zip_path = Path(EXPORTS_PATH) / f"Complete_Bid_Submission_{job_id[:8]}.zip"
    temp_cert_pdfs: list[Path] = []

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.write(xlsx_path, arcname=f"01_{xlsx_path.name}")
        zf.write(docx_path, arcname=f"02_{docx_path.name}")
        zf.write(pqr_pdf, arcname=f"03_{pqr_pdf.name}")

        for idx, cert in enumerate(pqr.get("matched_certificates") or [], start=1):
            safe_std = str(cert.get("standard_code") or "STD").replace("/", "_").replace(" ", "_").replace(":", "_")
            cert_file = Path(str(cert.get("file_path") or ""))
            if cert_file.exists() and cert_file.is_file():
                zf.write(cert_file, arcname=f"04_Certificates/{idx:02d}_{cert['cert_id']}_{safe_std}.pdf")
            else:
                tmp_pdf = Path(EXPORTS_PATH) / f"_tmp_{cert['cert_id']}.pdf"
                _render_certificate_dossier_pdf(cert, tmp_pdf)
                temp_cert_pdfs.append(tmp_pdf)
                zf.write(tmp_pdf, arcname=f"04_Certificates/{idx:02d}_{cert['cert_id']}_{safe_std}_Dossier.pdf")

        zf.write(prebid_xlsx, arcname=f"05_{prebid_xlsx.name}")

    for tp in temp_cert_pdfs:
        tp.unlink(missing_ok=True)
    return zip_path
