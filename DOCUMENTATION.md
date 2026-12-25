# Agentic AI RFP Response System — Complete Technical Documentation

**Project:** Autonomous Tender Response Pipeline for Cable Manufacturers  
**Stack:** Python 3.13 · FastAPI · LangGraph · Groq (Llama-4-Scout) · BGE-M3 · ChromaDB · SQLite · React 19 · Vite · Zustand · TypeScript  
**LLM:** `meta-llama/llama-4-scout-17b-16e-instruct` via Groq (free tier)  
**Embeddings:** `BAAI/bge-m3` (1024-dim, cosine similarity)

---

## Table of Contents

1. [Project Overview](#1-project-overview)
2. [System Architecture](#2-system-architecture)
3. [Every File Explained](#3-every-file-explained)
4. [Agent Pipeline — Deep Dive](#4-agent-pipeline--deep-dive)
5. [Data Flow End-to-End](#5-data-flow-end-to-end)
6. [Portal Discovery System](#6-portal-discovery-system)
7. [RAG Pipeline](#7-rag-pipeline)
8. [FastAPI Backend](#8-fastapi-backend)
9. [React Frontend](#9-react-frontend)
10. [Human-in-the-Loop](#10-human-in-the-loop)
11. [Database Design](#11-database-design)
12. [Security](#12-security)
13. [Production-Grade Features](#13-production-grade-features)
14. [What Makes It Special](#14-what-makes-it-special)
15. [Known Limitations](#15-known-limitations)
16. [How to Run — Step by Step](#16-how-to-run--step-by-step)
17. [Configuration Reference](#17-configuration-reference)
18. [How to Add a New Portal](#18-how-to-add-a-new-portal)
19. [How to Add New SKUs / Products](#19-how-to-add-new-skus--products)
20. [What to Add Next](#20-what-to-add-next)
21. [API Reference](#21-api-reference)

---

## 1. Project Overview

### What it does

This system automates the full lifecycle of responding to Indian government cable-supply tenders (Notice Inviting Tenders / RFPs). It discovers relevant tenders from live procurement portals, downloads the NIT PDF, extracts specifications, matches them to a product catalogue using semantic RAG, calculates a priced Bill of Materials, and drafts a formal bid proposal — in minutes instead of days.

### Who it is for

Cable manufacturers' sales and bid teams who monitor government procurement portals (RITES, IREPS, BHEL, NTPC, GeM) and manually respond to tenders. Each tender response currently takes 2–5 days of manual work across sales, engineering, and pricing teams.

### Business Impact

| Traditional Process | This System |
|---|---|
| 2–5 days per RFP response | 3–10 minutes |
| 3–5 people involved | 1 person to review & approve |
| Miss tenders due to portal monitoring gap | Autonomous portal scanning |
| Spreadsheet pricing errors | Deterministic calculation |
| Inconsistent proposal formatting | Standardized LLM-generated proposal |

---

## 2. System Architecture

```
┌─────────────────────────────────────────────────────────────────────┐
│                        USER BROWSER                                  │
│  React 19 + TypeScript + Zustand                                    │
│  ┌──────────────┐ ┌──────────────┐ ┌──────────────┐ ┌───────────┐ │
│  │DiscoveryPanel│ │PipelinePanel │ │HumanReview   │ │Proposal   │ │
│  │(mode select) │ │(SSE progress)│ │Panel (HITL)  │ │Panel      │ │
│  └──────────────┘ └──────────────┘ └──────────────┘ └───────────┘ │
└───────────────────────────┬─────────────────────────────────────────┘
                            │ HTTP REST + SSE
                            ▼
┌─────────────────────────────────────────────────────────────────────┐
│                    FASTAPI BACKEND (:9571)                           │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────────────────┐  │
│  │POST /discover│  │POST /jobs    │  │GET /jobs/{id}/stream SSE │  │
│  │(PDF download)│  │(start agent) │  │(real-time progress)      │  │
│  └──────────────┘  └──────────────┘  └──────────────────────────┘  │
│  ┌────────────────────────────────────────────────────────────────┐ │
│  │                    job_manager.py                               │ │
│  │  JobRecord (dataclass) + asyncio.Queue (SSE bridge)            │ │
│  │  ThreadPoolExecutor (LangGraph runs in thread)                 │ │
│  └──────────────────────────┬─────────────────────────────────────┘ │
└─────────────────────────────┼───────────────────────────────────────┘
                              │ thread executor
                              ▼
┌─────────────────────────────────────────────────────────────────────┐
│              LANGGRAPH STATE MACHINE (src/master_agent.py)           │
│                                                                      │
│  discovery_node → extraction_node → decomposition_node              │
│       │                │                   │                         │
│  DiscoveryAgent   LocalPDFSalesAgent  DecompositionAgent            │
│  (DDG + Scrapers) (BOQ detection)    (3-way LLM split)              │
│                                           │                          │
│                              technical_node (TechnicalAgent)        │
│                              RAG: BGE-M3 + ChromaDB                 │
│                                    │                                 │
│                         confidence_router()                          │
│                         ↙                 ↘                         │
│              human_review_node      pricing_node                    │
│              (HITL pause)           (PricingAgent)                  │
│                         ↘                 ↙                         │
│                      synthesis_node (SynthesisAgent)                │
│                      Llama-4-Scout → formal bid letter              │
└─────────────────────────────────────────────────────────────────────┘
         │                    │                    │
         ▼                    ▼                    ▼
  DuckDuckGo Search    ChromaDB (BGE-M3)    SQLite (pricing)
  Portal Scrapers      data/vectordb_       pricing_data.db
  (RITES/IREPS/BHEL)   catalogue/ +        (52 SKUs + 11 services)
                       vectordb_tenders/
```

### Technology Stack

| Layer | Technology | Why |
|---|---|---|
| Agent Orchestration | LangGraph (StateGraph) | Conditional routing, state management, streaming |
| LLM | Groq Llama-4-Scout-17B | Free tier, high TPM, fast inference |
| Embeddings | BAAI/bge-m3 (1024-dim) | Multilingual, strong technical retrieval |
| Vector DB | ChromaDB (cosine) | Local, no API key, fast |
| Pricing DB | SQLite | Zero-dependency, reliable |
| Web Framework | FastAPI + uvicorn | Async, SSE support, auto-docs |
| SSE | sse-starlette | Server-Sent Events for streaming |
| Frontend | React 19 + Vite | Fast HMR, TypeScript |
| State Management | Zustand | Minimal, no boilerplate |
| Web Scraping | DuckDuckGo (ddgs) + requests | Free, no API key |
| PDF Parsing | PyPDFLoader (langchain) | Handles complex multi-page docs |
| Retry Logic | tenacity | Exponential backoff on Groq 429s |

---

## 3. Every File Explained

### Root Level

| File | Purpose |
|---|---|
| `ingest.py` | **One-time setup script.** Deletes and rebuilds `data/vectordb_catalogue/` from `data/pdfs/` using BGE-M3 embeddings. Run once after adding new catalogue PDFs. |
| `setup_sql.py` | **One-time setup script.** Creates/rebuilds `pricing_data.db` with 52 cable SKUs and 11 service entries. Run after adding new products. |
| `requirements.txt` | All Python dependencies with minimum version pins. |
| `.env` | API keys: `GROQ_API_KEY`, `TAVILY_API_KEY` (optional), `APP_PASSWORD` (optional). Never committed. |
| `env.example` | Template for `.env`. |
| `app.py` | Legacy Streamlit frontend (deprecated, kept for reference). |

### `src/` — Agent Layer

| File | Purpose | Key Classes/Functions |
|---|---|---|
| `config.py` | **Central config.** All paths, model names, constants. All agents import from here. No magic strings elsewhere. | All constants |
| `master_agent.py` | **LangGraph graph definition.** Defines `AgentState`, all 7 node functions, conditional routing, compiles the graph. | `app` (compiled graph), `NODE_PROGRESS` |
| `technical_agent.py` | **RAG engine.** Embeds query with BGE-M3, searches both catalogue + tenders ChromaDB, asks Llama to match to SKU IDs. | `TechnicalAgent`, `_get_shared_embeddings()` |
| `pdf_sales_agent.py` | **PDF extraction.** Multi-pass: header pages (1-5) + BOQ detection (up to 50 pages). Extracts title, authority, deadline, cable specs, quantities. | `LocalPDFSalesAgent`, `_find_boq_pages()` |
| `pricing_agent.py` | **Semantic pricing bridge.** Sends all 52 SKUs to LLM, matches technical descriptions to exact SKU IDs, calculates BOM with margin. | `PricingAgent` |
| `decomposition_agent.py` | **RFP splitter.** Takes raw_text and splits into: material_reqs (cables), testing_reqs (tests/certifications), commercial_reqs (delivery/payment). | `DecompositionAgent` |
| `synthesis_agent.py` | **Proposal writer.** Takes all upstream outputs, generates formal bid letter with executive summary, technical compliance, pricing table, delivery/warranty. Falls back to f-string template if LLM fails. | `SynthesisAgent` |
| `discovery_agent.py` | **Tender finder.** DuckDuckGo search → PDF download. Falls back to known verified NIT sources. Fresh results first, fallbacks second. | `DiscoveryAgent`, `KNOWN_NIT_SOURCES` |
| `ingest_service.py` | **Auto-ingest.** Ingests newly downloaded NIT PDFs into `vectordb_tenders/` in a background thread. Called after every PDF download. | `ingest_pdf_to_tenders_db()` |
| `sales_agent.py` | Legacy Selenium scraper (kept for simulation/web_scrape modes). | `SalesAgent` |

### `src/portals/` — Portal Registry

| File | Purpose |
|---|---|
| `__init__.py` | Package marker. |
| `base.py` | `BasePortalScraper` abstract class. All scrapers implement `discover()` and `download_nit()`. Contains `CABLE_KEYWORDS` list. |
| `registry.py` | `PortalRegistry` — runs all scrapers concurrently via `ThreadPoolExecutor`, picks highest-scoring result. |
| `psu_scraper.py` | `RITESScraper`, `IREPSScraper`, `BHELScraper`, `NTPCScraper` — per-PSU implementations using Playwright + requests. |
| `gem_scraper.py` | `GeMMScraper` — GeM portal via Playwright (bid details, not NIT PDFs). |

### `src/utils/` — Shared Utilities

| File | Purpose |
|---|---|
| `__init__.py` | Package marker. |
| `json_utils.py` | `clean_json_output()` — strips markdown fences + thinking blocks. `extract_json()` — finds first valid JSON array/object anywhere in LLM response text. |
| `retry.py` | `invoke_with_retry()` — wraps LangChain `chain.invoke()` with tenacity: 3 attempts, exponential backoff 2s→4s→8s, catches Groq `ResourceExhausted`/`ServiceUnavailable`. |
| `logging_config.py` | `setup_logging()` — structured stdout logging, suppresses chromadb/httpx noise. |

### `backend/` — FastAPI Layer

| File | Purpose |
|---|---|
| `main.py` | FastAPI app, CORS config, router mounts, Windows SSE fix, logging init. |
| `models.py` | All Pydantic request/response schemas: `CreateJobRequest`, `JobStatusResponse`, `TenderCandidate`, `DiscoverResponse`, `ProposalResult`, etc. |
| `job_manager.py` | `JobRecord` dataclass, `_jobs` in-memory store, `start_pipeline()` async entry point, `_run_graph_sync()` in ThreadPoolExecutor, SSE event queue bridge. |
| `routers/jobs.py` | All REST endpoints: `/discover`, `/upload-rfp`, `/jobs` CRUD, `/jobs/{id}/stream` SSE, `/jobs/{id}/resume`, `/jobs/{id}/result`. |

### `frontend/src/` — React Layer

| File | Purpose |
|---|---|
| `App.tsx` | Root component. Wraps all panels in `ErrorBoundary`. Layout. |
| `store/jobStore.ts` | Zustand store: `jobId`, `status`, `progressPct`, `selectedSku`, `finalQuote`, `draftResponse`, `candidates`, `lowConfidenceItems`, `streamKey`. |
| `hooks/useJobStream.ts` | `EventSource` lifecycle hook. Listens to `node_start`, `node_complete`, `interrupted`, `complete`, `error` SSE events. Updates store. |
| `api/client.ts` | Typed fetch wrappers for all backend endpoints. |
| `api/types.ts` | TypeScript interfaces mirroring Pydantic models. |
| `components/ErrorBoundary.tsx` | Class component catches render errors, shows "Component failed" with retry button instead of blank screen. |
| `components/discovery/DiscoveryPanel.tsx` | Mode selector (Demo/Autonomous/PDF/URL), portal checkboxes, calls `/discover` then `/jobs`. Shows `RfpSummaryCard` with extracted tender + all candidates. |
| `components/pipeline/PipelinePanel.tsx` | Agent step cards, progress bar, technical match table. SSE-driven. Polling fallback every 2s. |
| `components/hitl/HumanReviewPanel.tsx` | Shows low-confidence items, feedback textarea, "Approve & Continue" button. |
| `components/proposal/ProposalPanel.tsx` | Pricing table with subtotals, proposal text area, copy button. |

### `data/`

| Path | Purpose |
|---|---|
| `data/pdfs/` | Product catalogue PDFs — input to `ingest.py`. Only `Standard_Catalogue_Cables.pdf` and `Wires-Wiring-Catalogue.pdf` are indexed. |
| `data/vectordb_catalogue/` | BGE-M3 ChromaDB for product catalogue (114 chunks, cosine). |
| `data/vectordb_tenders/` | BGE-M3 ChromaDB for downloaded NIT PDFs (grows automatically). |
| `data/downloads/` | Downloaded NIT PDFs (UUID filenames). |
| `data/mock_rfp.json` | Demo mode fixture: Delhi Metro cable tender. |

---

## 4. Agent Pipeline — Deep Dive

### Node 1: `discovery_node`
- **Input:** `portal_names`, `skip_discovery` flag
- **Output:** `pdf_path` (local file path)
- **Logic:** If `skip_discovery=True` (reiterate path), returns `{}`. Otherwise calls `DiscoveryAgent.run()` which: (1) runs DDG queries, (2) falls back to `KNOWN_NIT_SOURCES`, (3) tries to download each candidate PDF in order of relevance score.
- **Auto-ingest:** After saving, calls `ingest_pdf_to_tenders_db()` in background thread.

### Node 2: `extraction_node`
- **Input:** `pdf_path`
- **Output:** `rfp_data` dict with `title`, `authority`, `deadline`, `raw_text`
- **Logic:** `LocalPDFSalesAgent` runs two passes: (1) header pages 1-5 for metadata, (2) BOQ detection scanning up to 50 pages for quantity tables. Sends combined text to Llama-4-Scout.
- **Skip condition:** If `rfp_data` already populated (reiterate path).

### Node 3: `decomposition_node`
- **Input:** `rfp_data.raw_text`
- **Output:** `technical_reqs`, `testing_reqs`, `commercial_reqs`
- **Logic:** Single LLM call to split raw text into 3 categories. Text truncated to `MAX_DECOMP_CHARS=12000` before sending.
- **Skip condition:** `skip_decomposition=True`

### Node 4: `technical_node`
- **Input:** `technical_reqs`, `technical_feedback`
- **Output:** `selected_sku` list, `needs_human_review` bool
- **Logic:** BGE-M3 similarity search (k=10) across catalogue + tenders DBs → dedup by content hash → send context + 52-SKU list + query to Llama → parse JSON array. Sets `needs_human_review = any(conf < 70%)`.
- **Fallback:** If `technical_reqs` < 20 chars, uses `rfp_data.raw_text` directly.

### Node 5: `confidence_router`
- **Logic:** Returns `"human_review"` if `needs_human_review`, else `"pricing"`.

### Node 6: `human_review_node` (conditional)
- **Logic:** Placeholder node. `job_manager.py` intercepts after `technical` node and pauses the pipeline, emitting SSE `interrupted` event. Resumes via `POST /jobs/{id}/resume`.

### Node 7: `pricing_node`
- **Input:** `selected_sku` list (filtered: only cable items with real SKUs, deduped by SKU)
- **Output:** `final_quote` dict
- **Logic:** Sends full 52-SKU catalog + matched items to Llama → JSON matches → map back by `rfp_item_index` → calculate subtotals → query `service_pricing` table → apply 25% margin.

### Node 8: `synthesis_node`
- **Input:** All prior state
- **Output:** `draft_response` string
- **Logic:** Formats tech summary + pricing table → sends to Llama (temperature=0.3) → formal bid proposal. Falls back to `_format_fallback()` f-string template if LLM fails (synthesis never crashes the pipeline).

---

## 5. Data Flow End-to-End

```
User clicks "Autonomous Discovery"
    │
    ▼
POST /api/discover {mode: "autonomous", portals: ["rites", "ireps"]}
    │
    ├─ DiscoveryAgent._search_tenders()
    │     DDG queries → title-filtered results (must have "cable"/"tender" in title)
    │     + KNOWN_NIT_SOURCES as fallback
    │     Fresh DDG results first, known sources second
    │
    ├─ DiscoveryAgent._download_pdf(best_url)
    │     requests.get(verify=False) → saves to data/downloads/{uuid}.pdf
    │     → ingest_pdf_to_tenders_db() in background thread
    │
    ├─ LocalPDFSalesAgent.extract_rfp_data()
    │     pages[0:5] → header_text
    │     _find_boq_pages(all_pages) → boq_pages (pages with ≥2 quantity keywords)
    │     LLM call → {title, authority, deadline, technical_summary}
    │     → rfp_data
    │
    └─ Return DiscoverResponse {rfp_data, candidates: [{title, url, score, description}]}

POST /api/jobs {rfp_data, mode}
    │
    ├─ create_job() → JobRecord{job_id, event_queue}
    ├─ start_pipeline(job) → asyncio.get_event_loop().run_in_executor(thread, _run_graph_sync, job)
    └─ Return {job_id}

GET /api/jobs/{id}/stream (SSE)
    │
    └─ event_generator() drains job.event_queue
         ↑ events put by _run_graph_sync via loop.call_soon_threadsafe()

LangGraph stream (in thread):
    discovery → (skip, pdf_path already set)
    extraction → (skip, rfp_data already set)
    decomposition → technical_reqs, testing_reqs, commercial_reqs
    technical → [
        {rfp_item_name, selected_sku, quantity, confidence, reason},
        ...
    ]
    confidence_router → "pricing" (all ≥70%) or "human_review" (any <70%)
    pricing → {line_items, service_fees, base_total, margin_amount, final_total_price}
    synthesis → "**Bid Proposal: ...**\n\n..."

SSE events emitted:
    node_start: {node: "technical", message: "..."}
    node_complete: {node: "technical", progress_pct: 60, payload: {selected_sku: [...]}}
    complete: {job_id, draft_response}

Frontend (useJobStream hook):
    node_complete → setJobState({progressPct, selectedSku, finalQuote})
    complete → setJobState({status: "complete", draftResponse})
    onerror → poll /jobs/{id} every 2s as fallback
```

---

## 6. Portal Discovery System

### Architecture

```
PortalRegistry (concurrent)
    ├── RITESScraper     → known PDF URLs (direct download)
    ├── IREPSScraper     → Playwright + known PDF URL patterns
    ├── BHELScraper      → Playwright on NIC eProcure
    ├── NTPCScraper      → Playwright on NIC eProcure
    └── GeMMScraper      → Playwright on bidplus.gem.gov.in
                           (bids, not NIT PDFs)

DiscoveryAgent (primary used by pipeline)
    ├── DuckDuckGo text search (ddgs library)
    │     Title must contain: cable/wire/conductor/nit/tender/supply
    │     Skip: youtube/wikipedia/amazon/recruitment/review sites
    │     SSL: verify=False (handles .gov.in self-signed certs)
    └── KNOWN_NIT_SOURCES fallback list
          Fresh DDG results tried FIRST, then fallbacks
```

### Candidate Scoring (in backend/routers/jobs.py)
```python
score = count(CABLE_KEYWORDS in title+content)
if "nit" or "tender" or "supply of cable" in content: score += 2  # boost actual tenders
if "technical specification" or "spec sheet" in content: score -= 1  # penalize spec docs
```
Candidates sorted descending by score. Highest = BEST MATCH.

### SSL Certificate Handling
Government portals (`.gov.in`, `.ac.in`, `.nic.in`) often use self-signed certificates or corporate CA certificates not trusted by Python's default CA bundle. Both `requests.get()` calls in `_download_pdf()` use `verify=False` with `urllib3.disable_warnings()` to suppress the resulting warning. This is acceptable for downloading public government documents.

---

## 7. RAG Pipeline

### Database Architecture

```
data/vectordb_catalogue/    ← PRODUCT CATALOGUE ONLY
    Standard_Catalogue_Cables.pdf    → 108 chunks
    Wires-Wiring-Catalogue.pdf       → 6 chunks
    Total: 114 chunks, cosine distance

data/vectordb_tenders/      ← DOWNLOADED NIT PDFs (auto-grows)
    Each downloaded NIT PDF → up to 80 pages × ~3 chunks/page
    Grows automatically via ingest_service.py
```

**Why separate DBs?** Mixing tender docs with catalogue was the original bug — 70% of chunks were from tender documents, so SKU matching retrieved tender specs instead of product specs. Now catalogue retrieval is clean.

### Embedding Model: BGE-M3
- **Dimensions:** 1024 (vs 384 for MiniLM — 2.7× more expressive)
- **Multilingual:** Handles Hindi product names, IS standard references
- **Retrieval-optimised:** Trained specifically for dense retrieval tasks
- **Normalization:** `encode_kwargs={"normalize_embeddings": True}` required for cosine
- **Distance:** Cosine (`collection_metadata={"hnsw:space": "cosine"}`)
- **Cache:** `~/.cache/huggingface/hub/` — 500MB one-time download

### Retrieval (TechnicalAgent)
```python
results_catalogue = catalogue_db.similarity_search(query, k=10)
results_tenders   = tenders_db.similarity_search(query, k=10)
merged = deduplicate_by_content_hash(catalogue_results + tender_results)
context = "\n\n".join(chunk.page_content for chunk in merged)
```

### Chunk Parameters
- `chunk_size=800` chars (smaller than original 1000 — denser technical content)
- `chunk_overlap=150` chars (19% overlap vs original 10%)
- `RecursiveCharacterTextSplitter` with separators `["\n\n", "\n", " ", ""]`

---

## 8. FastAPI Backend

### Async/Sync Bridge
LangGraph's `.stream()` is synchronous and CPU/IO-heavy. FastAPI is async. Bridge:
```python
# Capture the event loop in the async context
job.loop = asyncio.get_event_loop()
# Run LangGraph in a thread
job.task = job.loop.run_in_executor(_executor, _run_graph_sync, job)
# _run_graph_sync calls:
job.loop.call_soon_threadsafe(job.event_queue.put_nowait, event)
```
`ThreadPoolExecutor(max_workers=4)` — max 4 concurrent pipeline runs.

### SSE Event Schema
```
event: node_start    data: {"node": "technical", "message": "..."}
event: node_complete data: {"node": "technical", "progress_pct": 60, "payload": {...}}
event: interrupted   data: {"message": "...", "low_confidence_items": [...]}
event: complete      data: {"job_id": "...", "draft_response": "..."}
event: error         data: {"message": "...", "node": "pricing"}
event: ping          data: {"ts": 1720598400}    ← every 15s keepalive
```

### Job Lifecycle
```
pending → running → complete
                 → interrupted → running (after resume) → complete
                 → failed
```

### In-Memory Job Store
Jobs live in `_jobs: dict[str, JobRecord]`. Restarting uvicorn loses all jobs. See §20 for Redis upgrade path.

---

## 9. React Frontend

### Component Tree
```
App
├── ErrorBoundary(Discovery)
│   └── DiscoveryPanel
│       ├── Mode selector tabs
│       ├── PortalSelector (autonomous mode)
│       └── RfpSummaryCard (after extraction)
│           ├── Tender metadata grid
│           ├── Technical summary
│           └── CandidateList (collapsible, click to expand)
├── ErrorBoundary(Pipeline)
│   └── PipelinePanel
│       ├── ProgressBar (driven by progressPct)
│       ├── AgentStepCards × 6 (idle/running/done states)
│       └── TechnicalMatchTable (with ConfidenceBadge)
├── ErrorBoundary(HumanReview)
│   └── HumanReviewPanel (only when status="interrupted")
│       ├── LowConfidenceItemList
│       ├── FeedbackTextarea
│       └── ApproveButton
└── ErrorBoundary(Proposal)
    └── ProposalPanel (only when status="complete")
        ├── PricingTable (with Rate/qty labels)
        └── ProposalTextarea + CopyButton
```

### Zustand Store Shape
```typescript
{
  jobId: string | null          // current job UUID
  streamKey: number             // increments to force SSE reconnect on resume
  status: "idle"|"running"|"interrupted"|"complete"|"failed"
  progressPct: number           // 0-100
  currentNode: string | null    // e.g. "technical"
  rfpData: Record<string,unknown> | null
  candidates: TenderCandidate[] // all discovered tenders, scored
  selectedSku: SkuMatch[]       // technical agent output
  finalQuote: Quote | null      // pricing agent output
  draftResponse: string         // synthesis agent output
  lowConfidenceItems: SkuMatch[] // items that triggered HITL
  error: string | null
}
```

### SSE + Polling Strategy
- Primary: `EventSource` connected to `/api/jobs/{id}/stream`
- On `onerror`: SSE closes without marking failed (pipeline may still be running in backend)
- Fallback: `setInterval` every 2s calls `GET /api/jobs/{id}` + `GET /api/jobs/{id}/result`
- On resume: `triggerReconnect()` increments `streamKey` → `useEffect` deps change → new `EventSource`

---

## 10. Human-in-the-Loop

### Flow
```
technical_node computes needs_human_review = any(confidence < 70)
    │
    ├─ False → pricing_node (direct path)
    │
    └─ True → human_review_node (pass-through in graph)
               job_manager.py detects needs_human_review after technical node
               emits SSE "interrupted" event
               returns from _run_graph_sync (pipeline pauses)

Frontend: status="interrupted" → HumanReviewPanel appears
    User types correction: "Item 1 needs Fire Survival cable, not FR PVC"
    Clicks "Approve & Continue"

POST /api/jobs/{id}/resume {technical_feedback: "..."}
    ├─ job.technical_feedback = feedback
    ├─ asyncio.create_task(resume_pipeline(job))
    └─ triggerReconnect() → new SSE stream

_run_resume_sync() re-runs with:
    skip_discovery=True, skip_decomposition=True
    technical_reqs from cached rfp_data["_technical_reqs"]
    technical_feedback = user's correction
    → technical_node → pricing_node → synthesis_node
```

### Confidence Routing
- Threshold: `CONFIDENCE_THRESHOLD = 70` (in `src/config.py`)
- Items with `confidence ≥ 70`: green badge, proceed automatically
- Items with `confidence < 70`: yellow/red badge, trigger HITL
- `confidence = None` (LLM forgot to set it): treated as 0, triggers HITL

---

## 11. Database Design

### SQLite: `pricing_data.db`

```sql
CREATE TABLE material_pricing (
    sku_id      TEXT PRIMARY KEY,
    description TEXT,
    unit_price  REAL,        -- INR per meter
    currency    TEXT         -- "INR"
);

CREATE TABLE service_pricing (
    service_id  TEXT PRIMARY KEY,
    description TEXT,
    cost        REAL         -- INR flat fee
);
```

**52 material SKUs** covering:
- Havells Home Shield FR PVC: 0.5–6.0 sqmm (₹12–₹105/m)
- Industrial Single Core: 10–50 sqmm (₹180–₹890/m)
- Multicore Round: 2–4 core (₹105–₹850/m)
- Riyadh LV cables: multiple types (₹25–₹900/m)
- **HV/MV cables added:**
  - 11kV XLPE: 1C 70–300 sqmm (₹850–₹6,800/m)
  - 33kV XLPE: 1C + 3C (₹4,500–₹15,500/m)
  - 66kV XLPE A2XWY: 1C 240–400 sqmm (₹4,500–₹18,000/m)
  - 132kV EHV: 1C 630 sqmm (₹42,000/m)
  - LT Armoured: 3C/4C multiple sizes (₹220–₹1,200/m)

**11 service entries:** Testing (HV Spark, Resistance, Flammability, Insulation, Aging), Packaging (Wooden/Steel drum), Logistics (Local, National), Certification (TPI, BIS).

---

## 12. Security

### What Exists
| Protection | Implementation |
|---|---|
| API keys in environment | `.env` file, never hardcoded, `.gitignore`d |
| Groq key check at startup | Each agent raises `ValueError` if key missing |
| `pricing_data.db` excluded from git | Listed in `.gitignore` |
| `data/vectordb*` excluded from git | Listed in `.gitignore` |
| Error boundaries in frontend | Prevents full-page crashes from leaking stack traces |
| Input validation | FastAPI Pydantic models on all endpoints |

### What Is Missing (for production hardening)
| Gap | Risk | Fix |
|---|---|---|
| No authentication on API | Anyone on network can burn Groq quota | Add `APP_PASSWORD` env var gate (code in `config.py`, not wired) |
| `verify=False` on PDF downloads | MITM possible on download | Acceptable for public gov docs; add cert bundle for production |
| In-memory job store | Jobs lost on restart | Add SQLite/Redis persistence (see §20) |
| No rate limiting on `/jobs` | Quota exhaustion by repeated calls | Add `slowapi` rate limiter |
| API keys exposed in `.env` | If `.env` accidentally committed | Already in `.gitignore`; add pre-commit hook |
| No HTTPS on backend | Traffic visible on network | Nginx reverse proxy with TLS for production |

---

## 13. Production-Grade Features

### Retry Logic (tenacity)
All LLM calls in all 5 agents are wrapped:
```python
@retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(min=2, max=10),
    retry=retry_if_exception_type((ResourceExhausted, ServiceUnavailable, DeadlineExceeded)),
    reraise=True,
)
```
Handles Groq 429 (rate limit), 503 (overload), 504 (timeout) — exponential backoff 2s→4s→8s.

### JSON Extraction Robustness (`src/utils/json_utils.py`)
```python
def extract_json(text):
    # 1. Strip <think>...</think> blocks (Llama-4 chain-of-thought)
    # 2. Strip ```json ... ``` fences
    # 3. Try direct json.loads()
    # 4. Find first [...] array in text
    # 5. Find first {...} object in text
    # 6. Raise JSONDecodeError only if all fail
```
Handles LLM responses that add prose before/after JSON, thinking blocks, inconsistent formatting.

### Graceful Fallbacks
- **Synthesis LLM fails** → f-string template (proposal still generated, never crashes)
- **Decomposition LLM fails** → `raw_text` passed through unchanged
- **DDG fails** → `KNOWN_NIT_SOURCES` list used
- **ChromaDB empty** → warning logged, pipeline continues with empty context
- **Non-cable items** → filtered from pricing (zero price), not included in proposal
- **SKU not found** → price estimated from voltage/size keywords in description

### Error Boundaries (Frontend)
Each panel wrapped independently:
```tsx
<ErrorBoundary label="Pipeline">
  <PipelinePanel />
</ErrorBoundary>
```
If `PipelinePanel` crashes (e.g. null `quantity.toLocaleString()`), only that panel shows the error box — rest of the app remains functional.

### Structured Logging
```
2026-07-14 12:30:04 | INFO     | src.technical_agent | Technical Agent: analyzing 1307 chars
2026-07-14 12:30:14 | INFO     | src.master_agent    | Low-confidence SKUs detected
2026-07-14 12:30:14 | WARNING  | src.pricing_agent   | Rate contract item 'cable' — unit rate basis
```
Millisecond timestamps, log level, module name, message. Suppresses chromadb/httpx/urllib3 noise.

---

## 14. What Makes It Special

### 1. Dual Vector DB Architecture
Separates product catalogue (for SKU matching) from downloaded NIT docs (for spec context). This was the critical fix — mixing them caused 70% of RAG results to be tender text instead of catalogue specs.

### 2. BGE-M3 for Technical Retrieval
1024-dim multilingual model purpose-built for dense retrieval. Correctly handles Indian standard references (IS:694, IEC 60227), Hindi abbreviations, and technical cable nomenclature where MiniLM fails.

### 3. Smart BOQ Detection
Instead of blindly reading 5 pages, scans all pages (up to 50) for pages containing ≥2 of: `["bill of quantities", "boq", "qty", "quantity", "nos.", "meters", "schedule of work"]`. Extracts actual quantities from Bill of Quantities tables when present.

### 4. Confidence-Gated HITL
Low-confidence SKU matches (< 70%) automatically pause the pipeline for human review. Human corrections flow back as `technical_feedback` to the re-run technical agent. Only Technical → Pricing → Synthesis re-runs (not the expensive discovery/extraction steps).

### 5. Real-Time SSE Pipeline Streaming
Each agent node emits SSE events as it completes. Frontend shows live progress without polling. 15s ping keepalive prevents connection drops.

### 6. Rate Contract Recognition
When no BOQ quantity is found (common for Indian EPC/turnkey tenders), correctly labels items as "Rate Contract" rather than defaulting to an arbitrary number, and adjusts pricing display accordingly.

---

## 15. Known Limitations

| Limitation | Root Cause | Impact | Workaround |
|---|---|---|---|
| Always gets same tender when DDG is blocked | Corporate SSL proxy blocks DuckDuckGo | Gets RITES 66kV NIT every time | Upload a PDF manually; or use different network |
| Quantities often "Rate Contract" | BOQ is in Financial Bid document (separate from public NIT) | Proposal shows unit rates, not total value | User can correct in HITL review |
| Only 2 catalogue PDFs indexed | Only Havells + Riyadh wires catalogues available | LV cables matched well, HV cables matched by DB SKUs only | Add more product datasheets to `data/pdfs/` and re-run `ingest.py` |
| 52 SKU catalogue is hardcoded | `setup_sql.py` hardcodes prices | Prices may be outdated | Re-run `setup_sql.py` with updated prices |
| Groq 100k tokens/day free limit | Groq free tier | ~2-3 full pipeline runs per day | Use separate Groq API key; or upgrade to Dev tier |
| No persistent job history | In-memory `_jobs` dict | Jobs lost on server restart | Add SQLite persistence (§20) |
| Playwright scrapers blocked by portals | .gov.in portals detect headless browsers | Portal Registry falls back to known PDFs | Add stealth plugins; use residential proxy |
| Portal homepages require CAPTCHA | NIC eProcure, eTenders use CAPTCHA on search | Can't search programmatically | Register for NIC data API |
| No HTTPS | Dev-only setup | Traffic visible on LAN | Nginx + Let's Encrypt for production |
| No auth gate | `APP_PASSWORD` constant exists but not wired | Anyone on network can use the API | Wire the password gate from `config.py` |

---

## 16. How to Run — Step by Step

### Prerequisites
- Python 3.10+
- Node.js 18+
- Google Chrome (for Playwright/Selenium fallback)
- ~1GB disk (BGE-M3 model cache)

### Step 1: Clone and Setup Environment
```bash
git clone <repo>
cd EY-Hackathon-RFP-

python3 -m venv venv
source venv/bin/activate  # Windows: venv\Scripts\activate
pip install -r requirements.txt
pip install langchain-huggingface playwright
python3 -m playwright install chromium
```

### Step 2: Configure API Keys
```bash
cp env.example .env
# Edit .env:
GROQ_API_KEY=gsk_...           # Required — get from console.groq.com (free)
TAVILY_API_KEY=tvly-...        # Optional — get from app.tavily.com
APP_PASSWORD=                   # Optional — leave empty for open access
```

### Step 3: Build the Pricing Database
```bash
python3 setup_sql.py
# Output: ✅ SQL Database updated with 52 Products and 11 Services.
```

### Step 4: Build the Vector Database
```bash
python3 ingest.py
# First run downloads BGE-M3 (~500MB) — takes 5-10 min
# Subsequent runs use cache
# Output: ✅ Vector DB built successfully! Chunks indexed: 114
```

### Step 5: Start the Backend
```bash
uvicorn backend.main:app --reload --port 9571
# Output: INFO: Application startup complete.
```

### Step 6: Start the Frontend
```bash
cd frontend
npm install
npm run dev
# Output: Local: http://localhost:9572/
```

### Step 7: Open the App
Navigate to **[http://localhost:9572](http://localhost:9572)**

### Using the App

**Demo Mode (fastest):**
1. Select "Demo" tab
2. Click "Start Pipeline"
3. Watch 6 agent steps progress in real time
4. If any SKU confidence < 70%, Human Review panel appears — type corrections or click Approve
5. Bid proposal appears in Final Bid Proposal section

**Autonomous Discovery:**
1. Select "Autonomous Discovery" tab
2. Check portals: RITES + IREPS (default)
3. Click "Start Pipeline"
4. System finds, downloads, and processes a real NIT PDF from RITES/IREPS
5. All discovered tenders shown — click any to expand details

**PDF Upload:**
1. Select "Upload PDF" tab
2. Choose any NIT PDF from your computer
3. Click "Start Pipeline"

---

## 17. Configuration Reference

All in `src/config.py`:

| Constant | Value | Description |
|---|---|---|
| `ROOT` | auto | Project root path (CWD-independent) |
| `CATALOGUE_DB_PATH` | `data/vectordb_catalogue` | BGE-M3 product catalogue ChromaDB |
| `TENDERS_DB_PATH` | `data/vectordb_tenders` | BGE-M3 tender NIT ChromaDB |
| `PRICING_DB_PATH` | `pricing_data.db` | SQLite pricing database |
| `PDFS_PATH` | `data/pdfs` | Source PDFs for ingest.py |
| `DOWNLOADS_PATH` | `data/downloads` | Downloaded NIT PDFs |
| `CATALOGUE_FILES` | List[str] | Only these PDFs indexed into catalogue DB |
| `LLM_MODEL` | `meta-llama/llama-4-scout-17b-16e-instruct` | Groq model |
| `LLM_TEMPERATURE` | `0` | Deterministic LLM output |
| `EMBEDDING_MODEL` | `BAAI/bge-m3` | HuggingFace embedding model |
| `EMBEDDING_DEVICE` | `cpu` | CPU inference (change to `cuda` for GPU) |
| `RAG_K` | `10` | Chunks retrieved per similarity search |
| `CHUNK_SIZE` | `800` | Characters per vector DB chunk |
| `CHUNK_OVERLAP` | `150` | Overlap between adjacent chunks |
| `PDF_MAX_PAGES` | `5` | Pages for header extraction |
| `BOQ_SEARCH_PAGES` | `50` | Max pages scanned for BOQ |
| `PDF_TEXT_LIMIT` | `12000` | Max chars sent per LLM call |
| `MAX_DECOMP_CHARS` | `12000` | Max chars for decomposition agent |
| `MARGIN_MULTIPLIER` | `1.25` | 25% overhead + profit margin |
| `DEFAULT_SERVICE_FEE` | `5000.0` | Default if no service matches |
| `CONFIDENCE_THRESHOLD` | `70` | Below this → HITL review |
| `TAVILY_MAX_RESULTS` | `10` | DDG/Tavily search results limit |
| `APP_PASSWORD_ENV_KEY` | `APP_PASSWORD` | Env var for auth gate |

---

## 18. How to Add a New Portal

1. **Create a scraper class** in `src/portals/psu_scraper.py`:
```python
class NewPortalScraper(BasePortalScraper):
    name = "newportal"
    base_url = "https://portal.example.com"

    def discover(self, keywords=None) -> list[dict]:
        # Return list of {title, url, portal, score} dicts
        results = []
        # ... use Playwright or requests to find tenders
        return results

    def download_nit(self, tender: dict) -> str | None:
        return self._download_url(tender["url"])
```

2. **Register it** in `src/portals/registry.py`:
```python
from src.portals.psu_scraper import NewPortalScraper
PORTAL_REGISTRY["newportal"] = NewPortalScraper
```

3. **Add to frontend** in `frontend/src/components/discovery/DiscoveryPanel.tsx`:
```typescript
const PORTALS = [
  ...existing portals,
  { id: 'newportal', label: 'New Portal Name' },
]
```

4. **Add known NIT sources** (optional) in `src/discovery_agent.py`:
```python
KNOWN_NIT_SOURCES = [
    ...existing sources,
    {
        "url": "https://portal.example.com/path/to/nit.pdf",
        "title": "Portal: Cable Supply NIT 2026",
        "content": "cable wire supply NIT tender ...",
    },
]
```

---

## 19. How to Add New SKUs / Products

### Add to Pricing Database
Edit `setup_sql.py` and add entries to the `materials` list:
```python
('MY_SKU_ID', 'Description of cable', unit_price_inr, 'INR'),
```
Then re-run:
```bash
python3 setup_sql.py
```

### Add Product Datasheets to RAG
1. Copy the PDF catalogue to `data/pdfs/`
2. Add filename to `CATALOGUE_FILES` in `src/config.py`:
```python
CATALOGUE_FILES = [
    "Standard_Catalogue_Cables.pdf",
    "Wires-Wiring-Catalogue.pdf",
    "New_Catalogue.pdf",   # add here
]
```
3. Re-run ingest:
```bash
python3 ingest.py
```

---

## 20. What to Add Next

### High Priority
| Feature | Why | How |
|---|---|---|
| **Auth gate** | Stop quota abuse | Wire `APP_PASSWORD` from config into FastAPI middleware |
| **Persistent job history** | Jobs lost on restart | Replace `_jobs` dict with SQLite table via `aiosqlite` |
| **Quantity correction in HITL** | User should be able to enter actual quantity | Add editable qty field in `HumanReviewPanel` |
| **More portal scrapers** | CPWD, BESCOM, MSEDCL have many cable tenders | Add to `src/portals/psu_scraper.py` following the pattern |
| **Proposal PDF download** | Professional deliverable | `reportlab` or `weasyprint` to render proposal as PDF |

### Medium Priority
| Feature | Why | How |
|---|---|---|
| **Redis job store** | Multi-instance deployment | Replace `_jobs` dict, `event_queue` with Redis Pub/Sub |
| **Bid history** | Track win/loss rate | SQLite table: `bids(id, date, tender, total_value, status)` |
| **User-uploadable price list** | Company-specific pricing | CSV upload endpoint → replaces `setup_sql.py` |
| **Auto price refresh** | Market rates change | Scheduled job to scrape supplier price APIs |
| **Multi-tender comparison** | Decide which tender to bid | Run pipeline on 3-5 tenders, show comparison table |

### Architecture Improvements
| Improvement | Current Gap | Fix |
|---|---|---|
| Pin LLM model version | `llama-4-scout` may change | Pin to a dated snapshot ID |
| GPU support | CPU-only BGE-M3 is slow | Set `EMBEDDING_DEVICE=cuda` if available |
| NIC data API | Portal scraping is fragile | Apply for official eProcure data API |
| Celery task queue | `ThreadPoolExecutor` doesn't survive uvicorn reload | Celery + Redis for durable task execution |
| Docker deployment | "works on my machine" | Dockerfile + docker-compose.yml |

---

## 21. API Reference

### `POST /api/discover`
Runs the acquisition phase and returns structured RFP data.

**Request:**
```json
{
  "mode": "simulation|web_scrape|pdf|autonomous",
  "url": "https://...",          // web_scrape only
  "file_id": "abc123",           // pdf only (from upload-rfp)
  "portals": ["rites", "ireps"]  // autonomous only
}
```
**Response:**
```json
{
  "rfp_data": {"title": "...", "authority": "...", "deadline": "...", "raw_text": "..."},
  "candidates": [{"title": "...", "url": "...", "portal": "rites", "score": 8, "is_best": true, "description": "..."}],
  "error": null
}
```

### `POST /api/upload-rfp`
Upload a PDF. Returns `file_id` for use in discover mode=pdf.

**Response:** `{"file_id": "abc123", "filename": "tender.pdf"}`

### `POST /api/jobs`
Create and start a pipeline job.

**Request:** `{"rfp_data": {...}, "mode": "simulation", "technical_feedback": ""}`  
**Response:** `{"job_id": "...", "status": "pending", "progress_pct": 0, ...}`

### `GET /api/jobs/{job_id}`
Poll job status. Used by frontend fallback polling.

### `GET /api/jobs/{job_id}/stream`
SSE stream of pipeline events. Connect and keep open.  
Events: `node_start`, `node_complete`, `interrupted`, `complete`, `error`, `ping`

### `POST /api/jobs/{job_id}/resume`
Resume after HITL review.  
**Request:** `{"technical_feedback": "Item 1 needs Fire Survival cable"}`

### `GET /api/jobs/{job_id}/result`
Get final proposal (only when `status=complete`).  
**Response:** `{"job_id": "...", "draft_response": "...", "final_quote": {...}, "selected_sku": [...], "rfp_data": {...}}`

### `DELETE /api/jobs/{job_id}`
Cancel a running job.

### `GET /api/health`
Liveness check. Returns `{"status": "ok", "version": "1.0.0"}`.
