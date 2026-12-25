# src/sales_agent.py — Headless URL Harvester & Demo Fixture Loader (Zero Selenium Popups)
import hashlib
import json
import logging
import time
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
import urllib3
from bs4 import BeautifulSoup

from src.config import DOWNLOADS_PATH, ROOT
from src.portals.base import ANTI_BOT_OR_LOGIN_MARKERS

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
logger = logging.getLogger(__name__)


class SalesAgent:
    """
    Handles Simulation Fixture loading and Live URL Tender Harvesting
    without spawning visible Selenium browser windows.
    """

    def __init__(self, mock_data_path: str | None = None):
        self.mock_data_path = mock_data_path or str(ROOT / "data" / "mock_rfp.json")

    def load_mock_data(self) -> dict:
        p = Path(self.mock_data_path)
        if not p.exists():
            return {"error": "Mock data file not found!"}
        data = json.loads(p.read_text(encoding="utf-8"))
        data.setdefault(
            "boq_items",
            [
                {
                    "line_no": "1",
                    "description": "1100V Grade, Single Core, 4.0 sq.mm Multistrand Flexible Copper Conductor Cable, FR PVC Insulated (IS 694)",
                    "quantity": 15000,
                    "unit": "m",
                    "citation": "Section II, Item 1",
                },
                {
                    "line_no": "2",
                    "description": "1100V Grade, 4 Core, 16 sq.mm Plain Annealed Copper Round Flexible Industrial Cable, PVC Insulated & PVC Sheathed (IS 694)",
                    "quantity": 5000,
                    "unit": "m",
                    "citation": "Section II, Item 2",
                },
            ],
        )
        from src.verification_engine import verify_boq_integrity

        data.setdefault("excluded_rows", [])
        data["boq_verification"] = verify_boq_integrity(
            boq_items=data["boq_items"],
            source_text=data.get("raw_text", ""),
            grid_items=data["boq_items"],
            excluded_rows=data["excluded_rows"],
            coverage_stats={"pages_total": 1, "pages_read": 1, "unreadable_scanned_pages": 0, "tables_parsed": 1},
        )
        return data

    def run_real_scrape(self, target_url: str) -> dict:
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
            )
        }
        try:
            resp = requests.get(target_url, headers=headers, timeout=25, verify=False)
            resp.raise_for_status()
        except Exception as e:
            return {"error": f"Could not reach URL ({target_url}): {e}"}

        ctype = (resp.headers.get("content-type") or "").lower()
        clean_path = urlparse(target_url).path.lower()

        if (
            "pdf" in ctype
            or resp.content[:5] == b"%PDF-"
            or clean_path.endswith((".pdf", ".xlsx", ".docx", ".zip"))
        ):
            ext = Path(clean_path).suffix or ".pdf"
            digest = hashlib.sha256(resp.content).hexdigest()[:16]
            dest = Path(DOWNLOADS_PATH) / f"url_{digest}{ext}"
            dest.write_bytes(resp.content)
            from src.pdf_sales_agent import LocalPDFSalesAgent

            data = LocalPDFSalesAgent(str(dest)).extract_rfp_data()
            data["source_url"] = target_url
            return data

        html_text = resp.text
        if any(m in html_text[:15000].lower() for m in ANTI_BOT_OR_LOGIN_MARKERS):
            return {
                "error": (
                    "Target portal page requires interactive human verification or vendor DSC login. "
                    "Please download the tender PDF/ZIP packet in your browser and use 'Upload Tender Packet'."
                )
            }

        soup = BeautifulSoup(html_text, "html.parser")

        for a in soup.find_all("a", href=True):
            href = a["href"].strip()
            if href.lower().split("?")[0].endswith((".pdf", ".zip", ".xlsx")):
                att_url = urljoin(target_url, href)
                try:
                    att_resp = requests.get(att_url, headers=headers, timeout=20, verify=False)
                    if att_resp.ok and len(att_resp.content) > 4096 and b"<html" not in att_resp.content[:200].lower():
                        ext = Path(urlparse(att_url).path).suffix or ".pdf"
                        digest = hashlib.sha256(att_resp.content).hexdigest()[:16]
                        dest = Path(DOWNLOADS_PATH) / f"url_att_{digest}{ext}"
                        dest.write_bytes(att_resp.content)
                        from src.pdf_sales_agent import LocalPDFSalesAgent

                        data = LocalPDFSalesAgent(str(dest)).extract_rfp_data()
                        data["source_url"] = target_url
                        return data
                except Exception:
                    continue

        for tag in soup(["script", "style", "noscript", "nav", "footer"]):
            tag.decompose()

        title = (soup.title.string.strip() if soup.title and soup.title.string else "") or "Web Scraped Tender"
        table_blocks = []
        for t_i, tbl in enumerate(soup.find_all("table")[:10], start=1):
            rows = []
            for tr in tbl.find_all("tr")[:60]:
                cells = [td.get_text(" ", strip=True) for td in tr.find_all(["th", "td"])]
                if any(cells):
                    rows.append("| " + " | ".join(cells) + " |")
            if len(rows) >= 2:
                table_blocks.append(f"[HTML Table {t_i}]\n" + "\n".join(rows))

        body_text = soup.get_text("\n", strip=True)[:14000]
        combined_raw = "\n\n".join(table_blocks + [body_text])[:18000]

        return {
            "rfp_id": f"WEB_{int(time.time())}",
            "title": title[:160],
            "authority": urlparse(target_url).netloc,
            "deadline": (datetime.now() + timedelta(days=21)).strftime("%Y-%m-%d"),
            "source_url": target_url,
            "raw_text": combined_raw,
        }
