# src/portals/registry.py — Concurrent Portal Harvester & Tender Inbox Orchestrator
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from src.db import list_tender_feed, upsert_tender_feed
from src.portals.gem_scraper import GeMMScraper
from src.portals.psu_scraper import (
    BHELScraper,
    CPPPScraper,
    IREPSScraper,
    NTPCScraper,
    RITESScraper,
)

logger = logging.getLogger(__name__)

PORTAL_REGISTRY = {
    "rites": RITESScraper,
    "ireps": IREPSScraper,
    "bhel":  BHELScraper,
    "ntpc":  NTPCScraper,
    "gem":   GeMMScraper,
    "cppp":  CPPPScraper,
}


class PortalRegistry:
    def __init__(self, portals: list[str] | None = None):
        selected = portals or ["rites", "ireps", "ntpc", "gem"]
        self.scrapers = {
            name: cls()
            for name, cls in PORTAL_REGISTRY.items()
            if name in selected
        }

    def harvest_candidates(self, keywords: list[str] | None = None) -> list[dict[str, Any]]:
        """Run selected portal harvesters concurrently and persist into Tender Inbox."""
        all_tenders: list[dict[str, Any]] = []
        if not self.scrapers:
            return list_tender_feed(limit=15)

        with ThreadPoolExecutor(max_workers=min(4, len(self.scrapers))) as pool:
            futures = {
                pool.submit(scraper.discover, keywords): name
                for name, scraper in self.scrapers.items()
            }
            for future in as_completed(futures, timeout=45):
                portal_name = futures[future]
                try:
                    tenders = future.result(timeout=25)
                    logger.info("[%s] harvested %d tenders", portal_name, len(tenders))
                    all_tenders.extend(tenders)
                except Exception as e:
                    logger.warning("[%s] harvester timed out/failed: %s", portal_name, e)

        all_tenders.sort(key=lambda t: t.get("score", 0), reverse=True)
        return all_tenders

    def discover_and_download(
        self, keywords: list[str] | None = None, preferred_tender_id: str | None = None
    ) -> tuple[str | None, list[dict[str, Any]]]:
        """
        Harvest portals (or pick a specific tender_id from the Tender Inbox)
        and download the highest-relevance accessible NIT packet.
        """
        all_tenders = self.harvest_candidates(keywords=keywords)

        if preferred_tender_id:
            all_tenders.sort(
                key=lambda t: (0 if t.get("tender_id") == preferred_tender_id else 1, -t.get("score", 0))
            )

        for tender in all_tenders[:8]:
            local = tender.get("local_file_path")
            if local and Path(local).exists():
                return str(local), all_tenders

            portal_name = tender.get("portal")
            scraper = self.scrapers.get(portal_name) or PORTAL_REGISTRY.get(portal_name, RITESScraper)()
            try:
                path = scraper.download_nit(tender)
                if path and Path(path).exists():
                    tender["local_file_path"] = path
                    upsert_tender_feed(tender)
                    return path, all_tenders
            except Exception as e:
                logger.warning("[%s] download attempt failed: %s", portal_name, e)

        return None, all_tenders


def get_available_portals() -> list[str]:
    return list(PORTAL_REGISTRY.keys())
