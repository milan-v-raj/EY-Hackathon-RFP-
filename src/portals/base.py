# src/portals/base.py — Stateful Compliant Base Portal Harvester
import asyncio
import hashlib
import logging
import sys
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

import requests
import urllib3

from src.config import DOWNLOADS_PATH
from src.db import upsert_tender_feed

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
logger = logging.getLogger(__name__)


def ensure_win32_proactor_loop() -> None:
    """Playwright spawns a Node subprocess and requires ProactorEventLoop on Windows."""
    if sys.platform == "win32":
        if not isinstance(asyncio.get_event_loop_policy(), asyncio.WindowsProactorEventLoopPolicy):
            asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

CABLE_KEYWORDS = [
    "cable", "cables", "wire", "wires", "xlpe", "armoured", "armored",
    "conductor", "lt cable", "ht cable", "ehv", "power cable", "control cable",
    "instrumentation cable", "frls", "lszh", "sqmm", "sq.mm", "11kv", "33kv", "66kv",
]

ANTI_BOT_OR_LOGIN_MARKERS = (
    "captcha", "enter the text shown", "verify you are human",
    "cloudflare", "turnstile", "digital signature", "dsc login",
)


class BasePortalScraper(ABC):
    """
    Base class for compliant government tender portal harvesters.
    Maintains a stateful HTTP session, deduplicates downloads by content hash,
    persists discovered tenders into SQLite `tender_feed`, and stops cleanly
    without attempting bypasses if a portal endpoint presents a CAPTCHA or login gate.
    """

    name: str = "base"
    base_url: str = ""

    def __init__(self):
        self.session = requests.Session()
        self.headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/126.0.0.0 Safari/537.36"
            ),
            "Accept": "text/html,application/xhtml+xml,application/pdf,*/*;q=0.9",
        }
        self.session.headers.update(self.headers)

    @abstractmethod
    def discover(self, keywords: list[str] | None = None) -> list[dict[str, Any]]:
        """Discover public tender listings and persist them to tender_feed."""

    @abstractmethod
    def download_nit(self, tender: dict[str, Any]) -> str | None:
        """Download public NIT PDF / ZIP / BOQ if accessible without gating."""

    def score_relevance(self, text: str) -> int:
        lower = (text or "").lower()
        hits = sum(1 for kw in CABLE_KEYWORDS if kw in lower)
        if any(k in lower for k in ("supply of", "nit", "tender", "procurement")):
            hits += 2
        if any(k in lower for k in ("civil", "canteen", "housekeeping", "recruitment")):
            hits -= 4
        return max(0, hits)

    @staticmethod
    def is_gated_html(html_text: str) -> bool:
        lower = (html_text or "")[:15000].lower()
        return any(m in lower for m in ANTI_BOT_OR_LOGIN_MARKERS)

    def persist_candidates(self, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        enriched = []
        for item in items:
            item.setdefault("portal", self.name)
            try:
                tid, corr_hit = upsert_tender_feed(item)
                item["tender_id"] = tid
                item["_corrigendum_detected"] = corr_hit
            except Exception as e:
                logger.debug("Could not persist tender candidate: %s", e)
            enriched.append(item)
        return enriched

    def _download_url(self, url: str) -> str | None:
        if not url:
            return None
        try:
            # First try standard TLS verification; fall back for NIC self-signed roots on .gov.in/.nic.in
            try:
                resp = self.session.get(url, timeout=25, stream=True, verify=True)
            except requests.exceptions.SSLError:
                if any(d in url.lower() for d in (".gov.in", ".nic.in", "rites.com", "bhel")):
                    logger.info("NIC/PSU certificate fallback used for %s", url[:70])
                    resp = self.session.get(url, timeout=25, stream=True, verify=False)
                else:
                    raise
            resp.raise_for_status()
            return self._save_attachment(resp, url)
        except Exception as e:
            logger.warning("[%s] URL download failed (%s): %s", self.name, url[:70], e)
            return None

    def _save_attachment(self, response: requests.Response, source_url: str) -> str | None:
        ctype = (response.headers.get("content-type") or "").lower()
        raw_bytes = response.content

        # Detect if server returned an HTML login/CAPTCHA page instead of a binary document
        if "text/html" in ctype or raw_bytes[:15].lstrip().startswith((b"<!DOCTYPE", b"<html", b"<HTML")):
            sample = raw_bytes[:8000].decode("utf-8", errors="ignore")
            if self.is_gated_html(sample):
                logger.info("[%s] Attachment gated by portal login/verification: %s", self.name, source_url[:70])
            return None

        ext = ".pdf"
        url_lower = source_url.lower().split("?")[0]
        if "zip" in ctype or url_lower.endswith(".zip"):
            ext = ".zip"
        elif "spreadsheet" in ctype or "excel" in ctype or url_lower.endswith(".xlsx"):
            ext = ".xlsx"
        elif "word" in ctype or url_lower.endswith(".docx"):
            ext = ".docx"
        elif not ("pdf" in ctype or raw_bytes[:5] == b"%PDF-"):
            return None

        if len(raw_bytes) < 4096:
            return None

        digest = hashlib.sha256(raw_bytes).hexdigest()[:16]
        dest = Path(DOWNLOADS_PATH) / f"{self.name}_{digest}{ext}"
        if not dest.exists():
            dest.write_bytes(raw_bytes)
            logger.info("[%s] Saved %d KB tender packet -> %s", self.name, len(raw_bytes) // 1024, dest.name)
        return str(dest)
