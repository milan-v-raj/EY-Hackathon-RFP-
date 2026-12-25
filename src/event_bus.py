# src/event_bus.py — Multi-Worker SSE Event Bus (Redis Pub/Sub in Prod / AsyncIO Queue Locally)
import asyncio
import json
import logging
from typing import Any, AsyncGenerator, Optional

from src.config import REDIS_URL

logger = logging.getLogger(__name__)

_SENTINEL = {"__sentinel__": True}


class EventBus:
    """
    Transparently routes real-time SSE job events and background worker dispatch:
      - When REDIS_URL is configured: publishes over Redis Pub/Sub channel `rfp:job:{job_id}`
        so multiple FastAPI workers and standalone `backend/worker.py` stream seamlessly.
      - When REDIS_URL is unset: uses thread-safe per-job in-memory asyncio.Queues.
    """

    def __init__(self):
        self.redis_url = REDIS_URL
        self._local_queues: dict[str, list[tuple[asyncio.AbstractEventLoop, asyncio.Queue]]] = {}
        self._sync_redis = None

    @property
    def is_redis(self) -> bool:
        return bool(self.redis_url)

    @property
    def backend_name(self) -> str:
        return "Redis Pub/Sub + Queue" if self.is_redis else "In-Memory AsyncIO"

    def _get_sync_redis(self):
        if not self.is_redis:
            return None
        if self._sync_redis is None:
            import redis

            self._sync_redis = redis.Redis.from_url(self.redis_url, decode_responses=True)
        return self._sync_redis

    def publish_sync(self, job_id: str, event_type: Optional[str], data: Optional[dict[str, Any]] = None) -> None:
        """Thread-safe publish callable from LangGraph worker threads or standalone worker.py."""
        payload = _SENTINEL if event_type is None else {"event": event_type, "data": json.dumps(data or {})}

        if self.is_redis:
            try:
                r = self._get_sync_redis()
                r.publish(f"rfp:job:{job_id}", json.dumps(payload))
                return
            except Exception as e:
                logger.warning("Redis publish failed for %s (%s); falling back to local bus", job_id, e)

        for loop, q in list(self._local_queues.get(job_id, [])):
            try:
                loop.call_soon_threadsafe(q.put_nowait, payload)
            except Exception:
                continue

    async def subscribe(self, job_id: str, ping_interval: int = 15) -> AsyncGenerator[dict[str, Any], None]:
        """Async generator yielding SSE dicts or None on sentinel."""
        if self.is_redis:
            try:
                import redis.asyncio as aioredis

                client = aioredis.from_url(self.redis_url, decode_responses=True)
                pubsub = client.pubsub()
                await pubsub.subscribe(f"rfp:job:{job_id}")
                elapsed = 0
                try:
                    while True:
                        msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
                        if msg and msg.get("data"):
                            parsed = json.loads(msg["data"])
                            if parsed.get("__sentinel__"):
                                yield {"__sentinel__": True}
                            else:
                                yield parsed
                            elapsed = 0
                        else:
                            elapsed += 1
                            if elapsed >= ping_interval:
                                import time

                                yield {"event": "ping", "data": json.dumps({"ts": int(time.time())})}
                                elapsed = 0
                finally:
                    await pubsub.unsubscribe(f"rfp:job:{job_id}")
                    await client.aclose()
                return
            except Exception as e:
                logger.warning("Redis subscribe unavailable (%s); falling back to local queue", e)

        loop = asyncio.get_running_loop()
        q: asyncio.Queue = asyncio.Queue()
        self._local_queues.setdefault(job_id, []).append((loop, q))
        elapsed = 0
        try:
            while True:
                try:
                    item = await asyncio.wait_for(q.get(), timeout=1.0)
                    yield item
                    elapsed = 0
                except asyncio.TimeoutError:
                    elapsed += 1
                    if elapsed >= ping_interval:
                        import time

                        yield {"event": "ping", "data": json.dumps({"ts": int(time.time())})}
                        elapsed = 0
        finally:
            subs = self._local_queues.get(job_id, [])
            self._local_queues[job_id] = [(lp, qq) for lp, qq in subs if qq is not q]

    def enqueue_task(self, task_payload: dict[str, Any]) -> bool:
        """Push a pipeline start/resume command to Redis worker queue."""
        if not self.is_redis:
            return False
        r = self._get_sync_redis()
        r.rpush("rfp:queue:jobs", json.dumps(task_payload))
        return True

    def pop_task_blocking(self, timeout_sec: int = 5) -> Optional[dict[str, Any]]:
        if not self.is_redis:
            return None
        r = self._get_sync_redis()
        res = r.blpop("rfp:queue:jobs", timeout=timeout_sec)
        if not res:
            return None
        return json.loads(res[1])


event_bus = EventBus()
