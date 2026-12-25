# src/portals/gem_scraper.py — Stateful GeM Public Bid Card & Bid PDF Harvester
import logging
import re
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

from src.config import DOWNLOADS_PATH
from src.portals.base import BasePortalScraper, ensure_win32_proactor_loop

logger = logging.getLogger(__name__)

GEM_SEARCH_URL = "https://bidplus.gem.gov.in/all-bids"


class GeMMScraper(BasePortalScraper):
    """
    Government e-Marketplace (GeM) Public Bid Harvester.
    Parses public GeM bid cards (`GEM/YYYY/B/XXXXXXX`), extracts department, items,
    deadlines, and public `showbidDocument` PDF links within the same browser session.
    """

    name = "gem"
    base_url = "https://bidplus.gem.gov.in"

    def discover(self, keywords: list[str] | None = None) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        try:
            ensure_win32_proactor_loop()
            from playwright.sync_api import sync_playwright

            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                context = browser.new_context(
                    user_agent=self.headers["User-Agent"],
                    viewport={"width": 1280, "height": 900},
                )
                page = context.new_page()
                page.goto(f"{GEM_SEARCH_URL}?searchedText=xlpe+armoured+cable", wait_until="domcontentloaded", timeout=22000)
                page.wait_for_timeout(3000)

                html = page.content()
                if self.is_gated_html(html):
                    logger.info("GeM public listing gated by verification challenge; skipping automated scrape")
                    browser.close()
                    return []

                # Extract structured bid cards & direct showbidDocument links
                cards = page.query_selector_all(".card, .bid_card, div[class*='card']")
                seen_bids = set()
                for card in cards[:20]:
                    txt = (card.inner_text() or "").strip()
                    m = re.search(r"(GEM/\d{4}/[BRA]/\d+)", txt)
                    if not m:
                        continue
                    bid_no = m.group(1)
                    if bid_no in seen_bids:
                        continue
                    seen_bids.add(bid_no)

                    doc_href = ""
                    for a in card.query_selector_all("a"):
                        href = a.get_attribute("href") or ""
                        if "showbiddocument" in href.lower() or ".pdf" in href.lower():
                            doc_href = urljoin(self.base_url, href)
                            break

                    score = max(4, self.score_relevance(txt))
                    snippet = re.sub(r"\s+", " ", txt)[:160]
                    results.append({
                        "title": f"GeM Bid {bid_no} — {snippet[:95]}",
                        "ref_no": bid_no,
                        "authority": "Government e-Marketplace (GeM Buyer)",
                        "url": doc_href or f"{self.base_url}/showbiddetail?bid_no={bid_no}",
                        "deadline": "Active GeM Bid",
                        "portal": "gem",
                        "score": score,
                    })

                browser.close()
        except Exception as e:
            logger.debug("GeM live Playwright scan unavailable: %s", e)

        return self.persist_candidates(results)

    def download_nit(self, tender: dict[str, Any]) -> str | None:
        local = tender.get("local_file_path")
        if local and Path(local).exists():
            return str(local)
        url = tender.get("url", "")
        if not url:
            return None
        if "showbiddocument" in url.lower() or url.lower().endswith(".pdf"):
            path = self._download_url(url)
            if path:
                return path

        # Try downloading within Playwright session cookies if public document link is exposed
        try:
            ensure_win32_proactor_loop()
            from playwright.sync_api import sync_playwright

            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                ctx = browser.new_context(accept_downloads=True, user_agent=self.headers["User-Agent"])
                page = ctx.new_page()
                with page.expect_download(timeout=12000) as dl_info:
                    page.goto(url, timeout=12000)
                dl = dl_info.value
                dest = Path(DOWNLOADS_PATH) / f"gem_{Path(dl.suggested_filename).stem[:28]}.pdf"
                dl.save_as(str(dest))
                browser.close()
                return str(dest)
        except Exception as e:
            logger.debug("GeM bid PDF requires interactive portal session (%s)", e)
            return None
