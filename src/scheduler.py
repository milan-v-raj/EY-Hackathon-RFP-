# src/scheduler.py — Standing Background Portal Harvesting & Email-Alert Scheduler
import asyncio
import logging
from datetime import datetime, timedelta
from typing import Any, Optional

from src.config import IMAP_HOST, SCHEDULER_ENABLED, SCHEDULER_INTERVAL_MINUTES
from src.db import (
    list_scheduler_runs,
    record_audit_log,
    record_scheduler_run,
    reverify_tender_lifecycles,
)
from src.email_ingest import poll_imap_inbox
from src.portals.registry import PortalRegistry

logger = logging.getLogger(__name__)


class PortalSchedulerService:
    """
    Async standing background scheduler running inside FastAPI lifespan (or standalone worker.py).
    Periodically harvests enabled government/PSU portals, checks vendor IMAP alert mailbox,
    tracks corrigendum changes, and records telemetry into `scheduler_runs`.
    """

    def __init__(self):
        self.enabled: bool = SCHEDULER_ENABLED
        self.interval_minutes: int = max(5, SCHEDULER_INTERVAL_MINUTES)
        self.portals: list[str] = ["rites", "ireps", "ntpc", "bhel", "gem"]
        self.is_running_cycle: bool = False
        self.last_run_at: Optional[str] = None
        self.next_run_at: Optional[str] = None
        self._task: Optional[asyncio.Task] = None
        self._stop_event = asyncio.Event()

    def start(self) -> None:
        if self._task and not self._task.done():
            return
        self._stop_event.clear()
        self._update_next_run()
        self._task = asyncio.create_task(self._loop(), name="portal_scheduler_loop")
        logger.info(
            "Standing Portal Scheduler initialized (enabled=%s, interval=%dm, portals=%s)",
            self.enabled,
            self.interval_minutes,
            self.portals,
        )

    async def stop(self) -> None:
        self._stop_event.set()
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    def _update_next_run(self) -> None:
        if self.enabled:
            self.next_run_at = (datetime.utcnow() + timedelta(minutes=self.interval_minutes)).isoformat()
        else:
            self.next_run_at = None

    def configure(
        self,
        enabled: Optional[bool] = None,
        interval_minutes: Optional[int] = None,
        portals: Optional[list[str]] = None,
    ) -> dict[str, Any]:
        if enabled is not None:
            self.enabled = enabled
        if interval_minutes is not None:
            self.interval_minutes = max(5, min(1440, int(interval_minutes)))
        if portals is not None and len(portals) > 0:
            self.portals = portals
        self._update_next_run()
        return self.get_status()

    async def _loop(self) -> None:
        while not self._stop_event.is_set():
            wait_sec = self.interval_minutes * 60
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=wait_sec)
                break
            except asyncio.TimeoutError:
                if self.enabled:
                    await self.run_cycle(trigger_type="SCHEDULED")
                self._update_next_run()

    async def run_cycle(
        self,
        trigger_type: str = "MANUAL",
        portals_override: Optional[list[str]] = None,
        actor_email: str = "scheduler@system",
        actor_role: str = "system",
    ) -> dict[str, Any]:
        if self.is_running_cycle:
            return {"status": "already_running", "message": "A harvesting cycle is already in progress"}

        self.is_running_cycle = True
        started = datetime.utcnow().isoformat()
        target_portals = portals_override or self.portals
        tenders_found = 0
        corrigenda = 0
        status = "SUCCESS"
        err_msg = ""

        try:
            loop = asyncio.get_event_loop()
            harvested = await loop.run_in_executor(
                None, lambda: PortalRegistry(portals=target_portals).harvest_candidates()
            )
            tenders_found += len(harvested)
            corrigenda += sum(1 for t in harvested if t.get("_corrigendum_detected"))

            # Re-verify active lifecycle status & archive expired tenders
            archived_expired = await loop.run_in_executor(None, reverify_tender_lifecycles)

            # Also poll official IMAP vendor alert mailbox if configured
            imap_res = await loop.run_in_executor(None, poll_imap_inbox)
            tenders_found += int(imap_res.get("ingested_count", 0))
            corrigenda += int(imap_res.get("corrigenda_detected", 0))

            # Portal Yield Anomaly Check against rolling historical average
            past_runs = [r for r in list_scheduler_runs(limit=7) if r.get("status") == "SUCCESS"]
            if past_runs:
                avg_yield = sum(int(r.get("tenders_found") or 0) for r in past_runs) / len(past_runs)
                if avg_yield >= 2.0 and tenders_found < avg_yield * 0.5:
                    status = "DEGRADED_YIELD_ALERT"
                    err_msg = f"Yield anomaly: found {tenders_found} tenders vs rolling average {avg_yield:.1f} (check portal pagination/DOM)"
            if archived_expired > 0 and not err_msg:
                err_msg = f"Auto-archived {archived_expired} expired tender(s)"
        except Exception as e:
            status = "FAILED"
            err_msg = str(e)
            logger.exception("Scheduled portal harvest cycle failed")
        finally:
            self.is_running_cycle = False
            self.last_run_at = datetime.utcnow().isoformat()
            self._update_next_run()

        run_id = record_scheduler_run(
            trigger_type=trigger_type,
            portals=target_portals,
            tenders_found=tenders_found,
            corrigenda_detected=corrigenda,
            status=status,
            error=err_msg,
            started_at=started,
        )
        record_audit_log(
            user_email=actor_email,
            user_role=actor_role,
            action="SCHEDULER_CYCLE",
            resource_type="scheduler",
            resource_id=run_id,
            details={
                "trigger_type": trigger_type,
                "portals": target_portals,
                "tenders_found": tenders_found,
                "corrigenda_detected": corrigenda,
                "status": status,
            },
        )
        return {
            "run_id": run_id,
            "status": status,
            "tenders_found": tenders_found,
            "corrigenda_detected": corrigenda,
            "error": err_msg or None,
        }

    def get_status(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "interval_minutes": self.interval_minutes,
            "portals": self.portals,
            "is_running_cycle": self.is_running_cycle,
            "last_run_at": self.last_run_at,
            "next_run_at": self.next_run_at,
            "imap_configured": bool(IMAP_HOST),
            "recent_runs": list_scheduler_runs(limit=10),
        }


scheduler_service = PortalSchedulerService()
