# app.py — Hugging Face Spaces Entrypoint (Free Gradio ZeroGPU + Full FastAPI /api/* Backend)
import logging
import os
import subprocess
import sys
from pathlib import Path

os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
os.environ.setdefault("TRANSFORMERS_NO_TORCHVISION", "1")

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("hf_entrypoint")

from setup_sql import ensure_db_initialized
from src.config import CATALOGUE_DB_PATH


def _bootstrap_runtime() -> None:
    """Initialize SQLite/Postgres schema, 88-SKU catalog, RBAC users & ChromaDB vector index."""
    logger.info("Bootstrapping RFP Enterprise database & catalog...")
    ensure_db_initialized()

    cat_dir = Path(CATALOGUE_DB_PATH)
    has_chroma = cat_dir.exists() and any(cat_dir.iterdir())
    if not has_chroma:
        logger.info("Building ChromaDB catalogue vector index (ingest.py)...")
        try:
            subprocess.run([sys.executable, "ingest.py"], check=True)
        except Exception as exc:
            logger.warning("ingest.py bootstrap warning (continuing with parametric PIM): %s", exc)


_bootstrap_runtime()

import gradio as gr
import uvicorn

try:
    import spaces  # Pre-installed on Hugging Face ZeroGPU Spaces
    _gpu_decorator = spaces.GPU(duration=30)
except ImportError:
    def _gpu_decorator(fn):  # type: ignore[misc]
        return fn

from backend.main import app as fastapi_app
from src.db import get_db_backend_name, list_all_skus, list_tender_feed
from src.golden_benchmark import run_golden_benchmark


@_gpu_decorator
def _run_benchmark_markdown() -> str:
    res = run_golden_benchmark()
    s = res["summary"]
    lines = [
        f"### Golden Benchmark Result: **{s['passed_cases']}/{s['total_cases']} PASSED** ({s['overall_pass_rate_pct']}%) in `{s['duration_ms']} ms`",
        f"- **Unsafe Substitution Escape Rate:** `{s['unsafe_escape_rate_pct']}%` (Target: `0.0%`)",
        f"- **Syntactic Top-1 Precision:** `{s['syntactic_top1_accuracy_pct']}%`",
        f"- **Semantic GTP Trap Catch Rate:** `{s['semantic_trap_catch_rate_pct']}%`",
        f"- **BOQ Completeness & Lifecycle Catch Rate:** `{s['completeness_catch_rate_pct']}%`",
        "",
        "| Case | Category | Verdict | Observed |",
        "|---|---|---|---|",
    ]
    for c in res["cases"]:
        badge = "PASS" if c["passed"] else "FAIL"
        lines.append(f"| `{c['case_id']}` | `{c['category']}` | **{badge}** | `{c['actual']}` |")
    return "\n".join(lines)


with gr.Blocks(title="Cable Tender & Bid Engineering Platform API (v3.5)") as demo:
    gr.Markdown(
        f"""
# Autonomous Cable Tender & Bid Engineering Platform — Backend API (Enterprise v3.5)

**Live FastAPI Backend Status:** `ONLINE` | **Database:** `{get_db_backend_name()}` | **Parametric SKUs:** `{len(list_all_skus())}` | **Active Inbox Tenders:** `{len(list_tender_feed(limit=100))}`

- **Health Endpoint:** `/api/health`
- **Interactive OpenAPI Docs:** `/docs`
- **Frontend Integration:** Point your Vercel React app's `VITE_API_BASE_URL` to this Space's `.hf.space` URL.
"""
    )
    run_btn = gr.Button("Run 14-Case Golden Engineering & Completeness Benchmark", variant="primary")
    out_md = gr.Markdown("Click the button above to execute the live 14-case verification benchmark.")
    run_btn.click(fn=_run_benchmark_markdown, inputs=[], outputs=[out_md])


# Remove FastAPI's JSON GET "/" route so Gradio renders at "/" while preserving all "/api/*" & "/docs" routes
fastapi_app.router.routes = [
    r for r in fastapi_app.router.routes if getattr(r, "path", None) != "/"
]

app = gr.mount_gradio_app(fastapi_app, demo, path="/")


if __name__ == "__main__":
    # Hugging Face Gradio Spaces always proxies external traffic to port 7860 (ZeroGPU reserves 7861 internally)
    uvicorn.run(app, host="0.0.0.0", port=7860)
