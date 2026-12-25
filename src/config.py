import os
from pathlib import Path

# Disable hf_xet chunked transfer which can stall unauthenticated Windows downloads
os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
os.environ.setdefault("TRANSFORMERS_NO_TORCHVISION", "1")

# Project root — always correct regardless of CWD
ROOT = Path(__file__).parent.parent

# Storage & Infrastructure (Zero-Docker SQLite/In-Memory local defaults; Postgres+Redis in prod)
DATABASE_URL        = os.environ.get("DATABASE_URL", "").strip()   # e.g. postgresql://rfp:rfp@postgres:5432/rfp_db
REDIS_URL           = os.environ.get("REDIS_URL", "").strip()      # e.g. redis://redis:6379/0

VECTORDB_PATH       = str(ROOT / "data" / "vectordb")
CATALOGUE_DB_PATH   = str(ROOT / "data" / "vectordb_catalogue")
TENDERS_DB_PATH     = str(ROOT / "data" / "vectordb_tenders")
PRICING_DB_PATH     = str(ROOT / "pricing_data.db")
CHECKPOINT_DB_PATH  = str(ROOT / "data" / "graph_checkpoints.db")
PDFS_PATH           = str(ROOT / "data" / "pdfs")
DOWNLOADS_PATH      = str(ROOT / "data" / "downloads")
EXPORTS_PATH        = str(ROOT / "data" / "exports")
CERTIFICATES_PATH   = str(ROOT / "data" / "certificates")

# Product catalogue PDFs — only these go into CATALOGUE_DB
CATALOGUE_FILES = [
    "Standard_Catalogue_Cables.pdf",
    "Wires-Wiring-Catalogue.pdf",
]

# LLM — defaults to Groq's active flagship openai/gpt-oss-120b (override via LLM_MODEL in .env)
LLM_MODEL        = os.environ.get("LLM_MODEL", "openai/gpt-oss-120b")
LLM_TEMPERATURE  = 0

# Embeddings — fast locally-cached MiniLM-L6-v2 on CPU by default (override via EMBEDDING_MODEL=BAAI/bge-m3 on GPU)
EMBEDDING_MODEL  = os.environ.get("EMBEDDING_MODEL", "sentence-transformers/all-MiniLM-L6-v2")
EMBEDDING_DEVICE = os.environ.get("EMBEDDING_DEVICE", "cpu")

# RAG
RAG_K         = 10
CHUNK_SIZE    = 800
CHUNK_OVERLAP = 150

# Document Extraction (layout-aware full-document scan)
PDF_MAX_PAGES    = 8
BOQ_SEARCH_PAGES = 400
PDF_TEXT_LIMIT   = 18000
MAX_DECOMP_CHARS = 20000

# Commercial Pricing & Metal Index Baseline (IEEMA / LME reference INR/kg)
LME_COPPER_INR_PER_KG    = 845.0
LME_ALUMINIUM_INR_PER_KG = 235.0
MARGIN_MULTIPLIER        = 1.22
GST_RATE                 = 0.18
DEFAULT_SERVICE_FEE      = 5000.0

# Routing
CONFIDENCE_THRESHOLD = 75

# Standing Portal Scheduler & Vendor Email-Alert Ingestion (Option 2)
SCHEDULER_ENABLED          = os.environ.get("SCHEDULER_ENABLED", "true").lower() in ("1", "true", "yes")
SCHEDULER_INTERVAL_MINUTES = int(os.environ.get("SCHEDULER_INTERVAL_MINUTES", "240"))
IMAP_HOST                  = os.environ.get("IMAP_HOST", "").strip()
IMAP_PORT                  = int(os.environ.get("IMAP_PORT", "993"))
IMAP_USER                  = os.environ.get("IMAP_USER", "").strip()
IMAP_PASS                  = os.environ.get("IMAP_PASS", "").strip()
IMAP_FOLDER                = os.environ.get("IMAP_FOLDER", "INBOX")

# Auth & RBAC (Option 8)
JWT_SECRET_KEY   = os.environ.get("JWT_SECRET_KEY", "dev-rfp-platform-secret-change-in-prod-2026")
JWT_EXPIRY_HOURS = int(os.environ.get("JWT_EXPIRY_HOURS", "24"))
AUTH_REQUIRED    = os.environ.get("AUTH_REQUIRED", "true").lower() in ("1", "true", "yes")
APP_PASSWORD_ENV_KEY = "APP_PASSWORD"

# Discovery
TAVILY_MAX_RESULTS = 10
JINA_BASE_URL      = "https://r.jina.ai/"

PORTAL_URLS = {
    "rites":    "https://www.rites.com/Tender",
    "ireps":    "https://www.ireps.gov.in",
    "bhel":     "https://eprocurebhel.co.in/nicgep/app",
    "ntpc":     "https://eprocurentpc.nic.in/nicgep/app",
    "gem":      "https://bidplus.gem.gov.in/all-bids",
    "cppp":     "https://eprocure.gov.in/eprocure/app",
}

# Create required directories on import
for _dir in [DOWNLOADS_PATH, CATALOGUE_DB_PATH, TENDERS_DB_PATH, EXPORTS_PATH, CERTIFICATES_PATH]:
    Path(_dir).mkdir(parents=True, exist_ok=True)
