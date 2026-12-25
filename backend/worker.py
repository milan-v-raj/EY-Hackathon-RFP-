# backend/worker.py — Standalone Production Worker (Redis Queue Consumer + Standing Portal Scheduler)
import asyncio
import logging
import signal
import sys
from concurrent.futures import ThreadPoolExecutor

from backend.job_manager import _run_graph_sync, _run_resume_sync, get_job
from src.db import init_db
from src.event_bus import event_bus
from src.scheduler import scheduler_service
from src.utils.logging_config import setup_logging

setup_logging()
logger = logging.getLogger(__name__)


async def _consume_redis_queue(stop_event: asyncio.Event) -> None:
    executor = ThreadPoolExecutor(max_workers=4)
    loop = asyncio.get_running_loop()
    logger.info("Worker listening on Redis queue 'rfp:queue:jobs' (redis=%s)", event_bus.is_redis)

    while not stop_event.is_set():
        if not event_bus.is_redis:
            await asyncio.sleep(5)
            continue
        try:
            task = await loop.run_in_executor(None, lambda: event_bus.pop_task_blocking(timeout_sec=3))
            if not task:
                continue
            action = task.get("action")
            job_id = task.get("job_id")
            job = get_job(job_id)
            if not job:
                logger.warning("Worker skipped missing job_id=%s", job_id)
                continue

            if action == "start":
                logger.info("Worker executing pipeline start for job %s", job_id)
                loop.run_in_executor(executor, _run_graph_sync, job)
            elif action == "resume":
                logger.info("Worker executing pipeline resume for job %s", job_id)
                loop.run_in_executor(executor, _run_resume_sync, job)
        except Exception as e:
            logger.warning("Worker queue poll error: %s", e)
            await asyncio.sleep(2)


async def main() -> None:
    init_db()
    stop_event = asyncio.Event()

    def _handle_stop(*_):
        logger.info("Worker shutting down...")
        stop_event.set()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, _handle_stop)
        except Exception:
            pass

    scheduler_service.start()
    try:
        await _consume_redis_queue(stop_event)
    finally:
        await scheduler_service.stop()


if __name__ == "__main__":
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())
    asyncio.run(main())
