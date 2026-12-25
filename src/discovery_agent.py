# src/discovery_agent.py — Portal-Scoped Web & Feed Tender Discovery Agent
import hashlib
import logging
import time
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

import requests
import urllib3
from bs4 import BeautifulSoup
from dotenv import load_dotenv

from src.config import DOWNLOADS_PATH, PDFS_PATH, PORTAL_URLS
from src.db import list_tender_feed, upsert_tender_feed
from src.portals.base import ANTI_BOT_OR_LOGIN_MARKERS

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
load_dotenv()
logger = logging.getLogger(__name__)

PORTAL_DOMAIN_FILTERS = {
    "rites": "site:rites.com",
    "ireps": "site:ireps.gov.in",
    "bhel":  "site:bhel.com OR site:eprocurebhel.co.in",
    "ntpc":  "site:ntpc.co.in OR site:eprocurentpc.nic.in",
    "gem":   "site:gem.gov.in",
    "cppp":  "site:eprocure.gov.in OR site:etenders.gov.in",
}

SKIP_DOMAINS = (
    "youtube.com", "wikipedia.org", "amazon.", "alibaba.", "submarinecablemap",
    "quora.com", "reddit.com", "facebook.com", "instagram.com",
    "tenderdetail", "tendernews", "tendertiger", "bing.com",
    "recruitment", "vacancy", "admit-card", "result",
)


class DiscoveryError(Exception):
    pass


class DiscoveryAgent:
    """
    Portal-aware discovery agent combining:
      1. Domain-scoped DuckDuckGo search (`site:rites.com`, `site:ireps.gov.in`, etc.)
      2. PortalRegistry concurrent harvesters
      3. Persistent SQLite `tender_feed` cache & local verified PSU NIT fallbacks
    """

    def discover(self, portals: list[str] | None = None) -> list[dict[str, Any]]:
        selected = portals or list(PORTAL_URLS.keys())
        return self._search_tenders(selected)

    def run(self, portals: list[str] | None = None) -> str | None:
        selected = portals or list(PORTAL_URLS.keys())
        results = self._search_tenders(selected)
        if not results:
            raise DiscoveryError(f"No tender candidates discovered for portals: {selected}")

        for item in results:
            local = item.get("local_file_path")
            if local and Path(local).exists():
                return str(local)
            url = item.get("url", "")
            if not url or url.startswith("Local "):
                continue
            try:
                path = self._download_pdf(url)
                if path:
                    item["local_file_path"] = path
                    upsert_tender_feed(item)
                    return path
            except Exception as e:
                logger.debug("Candidate download skipped (%s): %s", url[:70], e)

        return None

    def _search_tenders(self, portals: list[str]) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        seen_urls: set[str] = set()

        # Build portal-targeted queries so `portals` parameter actually controls search!
        site_clauses = [PORTAL_DOMAIN_FILTERS[p] for p in portals if p in PORTAL_DOMAIN_FILTERS]
        queries = []
        if site_clauses:
            joined_sites = " OR ".join(f"({c})" for c in site_clauses[:4])
            queries.append(f"({joined_sites}) (cable OR XLPE OR armoured) (NIT OR tender) filetype:pdf")
        queries.append("India PSU government NIT tender supply of XLPE armoured power cable PDF")

        try:
            from ddgs import DDGS

            for q in queries:
                try:
                    hits = list(DDGS().text(q, max_results=8))
                    for h in hits:
                        url = h.get("href", "").strip()
                        title = h.get("title", "").strip()
                        body = h.get("body", "").strip()
                        if not url or url in seen_urls:
                            continue
                        if any(d in url.lower() for d in SKIP_DOMAINS):
                            continue
                        if not any(
                            k in (title + " " + body).lower()
                            for k in ("cable", "wire", "xlpe", "conductor", "armoured")
                        ):
                            continue

                        inferred_portal = "web"
                        for p_key in portals:
                            if p_key in url.lower():
                                inferred_portal = p_key
                                break

                        seen_urls.add(url)
                        cand = {
                            "url": url,
                            "title": title,
                            "content": body,
                            "portal": inferred_portal,
                            "score": 6 if url.lower().endswith(".pdf") else 4,
                        }
                        cand["tender_id"], _ = upsert_tender_feed(cand)
                        results.append(cand)
                    if results:
                        break
                    time.sleep(1)
                except Exception as e:
                    logger.debug("DDG query skipped (%s): %s", q[:50], e)
        except ImportError:
            pass

        # Merge cached/persisted Tender Inbox items matching selected portals
        cached = list_tender_feed(limit=15)
        for row in cached:
            if portals and row.get("portal") not in portals and row.get("portal") != "local_nit":
                continue
            u = row.get("url") or row.get("local_file_path") or ""
            if u and u not in seen_urls:
                seen_urls.add(u)
                results.append({
                    "tender_id": row["tender_id"],
                    "url": row["url"],
                    "local_file_path": row.get("local_file_path", ""),
                    "title": row["title"],
                    "authority": row.get("authority", ""),
                    "deadline": row.get("deadline", ""),
                    "content": row.get("pqr_summary") or row["title"],
                    "portal": row.get("portal", "cached"),
                    "score": row.get("relevance_score", 5),
                })

        # Ensure local sample NITs are available if offline
        if not results:
            for fname, title, auth, portal in (
                (
                    "RITES_66KV_XLPE_Cable_NIT.pdf",
                    "RITES: Supply of 66kV 1C x 1000 sq.mm XLPE EHV Cable — Railway Traction",
                    "RITES Limited",
                    "rites",
                ),
                (
                    "BSES_33KV_Power_Cable_NIT.pdf",
                    "BSES Rajdhani: Supply of 33kV 3C x 400 sq.mm XLPE Armoured Power Cables",
                    "BSES Rajdhani Power Ltd",
                    "ntpc",
                ),
            ):
                fpath = Path(PDFS_PATH) / fname
                if fpath.exists():
                    results.append({
                        "url": f"Local Sample: {fname}",
                        "local_file_path": str(fpath),
                        "title": title,
                        "authority": auth,
                        "content": title,
                        "portal": portal,
                        "score": 8,
                    })

        results.sort(
            key=lambda r: (
                0 if (r.get("local_file_path") or r.get("url", "").lower().endswith(".pdf")) else 1,
                -int(r.get("score", 0)),
            )
        )
        return results

    def _download_pdf(self, url: str) -> str | None:
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
            )
        }
        resp = requests.get(url, headers=headers, timeout=25, verify=False)
        resp.raise_for_status()
        ctype = (resp.headers.get("content-type") or "").lower()

        if "pdf" in ctype or resp.content[:5] == b"%PDF-":
            return self._save_bytes(resp.content)

        html_text = resp.text
        if any(m in html_text[:15000].lower() for m in ANTI_BOT_OR_LOGIN_MARKERS):
            logger.info("Skipping gated URL (CAPTCHA/login boundary): %s", url[:70])
            return None

        soup = BeautifulSoup(html_text, "html.parser")
        for tag in soup.find_all("a", href=True):
            href = tag["href"]
            if href.lower().split("?")[0].endswith((".pdf", ".zip", ".xlsx")):
                full = urljoin(url, href)
                sub = requests.get(full, headers=headers, timeout=25, verify=False)
                if sub.ok and (b"%PDF-" in sub.content[:10] or len(sub.content) > 5120):
                    ext = Path(urlparse(full).path).suffix or ".pdf"
                    return self._save_bytes(sub.content, ext=ext)

        return None

    @staticmethod
    def _save_bytes(raw: bytes, ext: str = ".pdf") -> str | None:
        if len(raw) < 4096:
            return None
        digest = hashlib.sha256(raw).hexdigest()[:16]
        dest = Path(DOWNLOADS_PATH) / f"disc_{digest}{ext}"
        if not dest.exists():
            dest.write_bytes(raw)
        return str(dest)
