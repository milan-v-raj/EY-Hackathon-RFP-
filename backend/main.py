# backend/main.py — Enterprise FastAPI Server (Lifespan Scheduler, RBAC, Postgres/Redis Ready)
import asyncio
import logging
import os
import sys
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.routers.auth import router as auth_router
from backend.routers.bidding_tools import router as bidding_tools_router
from backend.routers.company import router as company_router
from backend.routers.jobs import router as jobs_router
from backend.routers.scheduler import router as scheduler_router
from backend.routers.verification import router as verification_router
from src.db import get_db_backend_name, init_db
from src.event_bus import event_bus
from src.scheduler import scheduler_service
from src.utils.logging_config import setup_logging

# Windows subprocess + SSE support (Playwright requires ProactorEventLoop on win32)
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

setup_logging()
logger = logging.getLogger(__name__)

# Avoid running duplicate embedded schedulers when dedicated backend/worker.py is active
USE_EXTERNAL_WORKER = os.environ.get("USE_EXTERNAL_WORKER", "false").lower() in ("1", "true", "yes")


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    if not USE_EXTERNAL_WORKER:
        scheduler_service.start()
    logger.info(
        "RFP Enterprise API ready | DB=%s | Bus=%s | EmbeddedScheduler=%s",
        get_db_backend_name(),
        event_bus.backend_name,
        not USE_EXTERNAL_WORKER,
    )
    try:
        yield
    finally:
        if not USE_EXTERNAL_WORKER:
            await scheduler_service.stop()


app = FastAPI(
    title="Autonomous Cable Tender & Bid Engineering Platform",
    version="3.5.0",
    description="Enterprise RFP Automation — Scheduler, Email Alerts, PQR Vault, Parametric Matching, Verification, MTO/RA Tools & RBAC",
    lifespan=lifespan,
)

_extra_origin = os.environ.get("FRONTEND_URL", "").strip()
_cors_origins = [
    "http://localhost:9572",
    "http://127.0.0.1:9572",
    "http://localhost:5173",
    "http://localhost:3000",
    "http://localhost:8080",
]
if _extra_origin:
    _cors_origins.append(_extra_origin)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_origin_regex=r"https://.*\.vercel\.app",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router, prefix="/api")
app.include_router(company_router, prefix="/api")
app.include_router(scheduler_router, prefix="/api")
app.include_router(verification_router, prefix="/api")
app.include_router(bidding_tools_router, prefix="/api")
app.include_router(jobs_router, prefix="/api")


@app.get("/")
def root_status():
    """Root health endpoint for Hugging Face Spaces & load balancers."""
    return {
        "service": "Autonomous Cable Tender & Bid Engineering Platform API",
        "status": "ok",
        "version": "3.5.0",
        "docs": "/docs",
        "health": "/api/health",
    }


@app.get("/api/health")
def health():
    return {
        "status": "ok",
        "version": "3.5.0",
        "db_backend": get_db_backend_name(),
        "event_bus": event_bus.backend_name,
    }
