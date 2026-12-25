# Technical Reference: Autonomous RFP Response System

> **Documentation Basis:** Static inspection of all repository source files, manifests, schemas, and data fixtures in `d:\SAP\rfp agent\EY-Hackathon-RFP-`. No repository scripts, servers, builds, or external tools were executed during the creation of this reference.

---

## Table of Contents

1. [Repository Overview & Purpose](#1-repository-overview--purpose)
2. [Architecture & Subsystem Map](#2-architecture--subsystem-map)
3. [Entry Points & Runtime Commands](#3-entry-points--runtime-commands)
4. [Module-by-Module Technical Breakdown](#4-module-by-module-technical-breakdown)
5. [Data Flow & State Lifecycles](#5-data-flow--state-lifecycles)
6. [Dependencies, Environment Variables & Data Assets](#6-dependencies-environment-variables--data-assets)
7. [Contributor Notes & Known Codebase Nuances](#7-contributor-notes--known-codebase-nuances)

---

## 1. Repository Overview & Purpose

This repository implements an **Autonomous B2B / Government Cable-Supply RFP Response System**. It automates the end-to-end tender response workflow for electrical cable and wire manufacturers:

1. **Acquisition & Discovery:** Acquires tender data from a local demo fixture (`data/mock_rfp.json`), a user-provided URL (Selenium), an uploaded PDF, or autonomous discovery across Indian government procurement portals (DuckDuckGo web search + RITES, IREPS, BHEL, NTPC, and GeM scrapers).
2. **Header & BOQ Extraction:** Uses `PyPDFLoader` and a two-pass LLM extraction pipeline (`LocalPDFSalesAgent`) to capture tender metadata (`title`, `authority`, `deadline`) and Bill of Quantities (BOQ) cable specifications/quantities.
3. **Requirement Decomposition:** Splits raw tender text into structured `material_reqs`, `testing_reqs`, and `commercial_reqs` (`DecompositionAgent`).
4. **RAG-Based SKU Matching:** Queries dual `BAAI/bge-m3` ChromaDB vector stores (`vectordb_catalogue` and `vectordb_tenders`) and matches cable requirements to exact SKUs from `pricing_data.db` with per-item confidence scores (`TechnicalAgent`).
5. **Confidence-Gated Human-in-the-Loop (HITL) Review:** Pauses pipeline execution when any matched item has `confidence < CONFIDENCE_THRESHOLD` (`70`), surfacing low-confidence matches in the React UI for engineering feedback before re-running downstream nodes (`job_manager.py`, `HumanReviewPanel.tsx`).
6. **BOM Pricing & Margin Calculation:** Maps matched SKUs to SQLite unit prices (`material_pricing`), matches testing/service fees (`service_pricing`), handles rate contracts and `km`-to-meter conversions, and applies a 25% margin (`PricingAgent`).
7. **Proposal Synthesis:** Compiles a formal bid letter in Markdown/text with an executive summary, technical compliance, pricing table, and delivery/warranty terms, with a deterministic template fallback (`SynthesisAgent`).

---

## 2. Architecture & Subsystem Map

The repository contains an **active production-style web stack** (FastAPI + React 19 + LangGraph) alongside **legacy and standalone scripts** retained in the repository.

### 2.1 Active vs. Legacy / Standalone Paths

| Classification | Paths | Status & Role |
|---|---|---|
| **Active Backend** | `backend/main.py`, `backend/models.py`, `backend/job_manager.py`, `backend/routers/jobs.py` | FastAPI REST + SSE server (`:9571`) managing acquisition, in-memory jobs, and LangGraph execution. |
| **Active Frontend** | `frontend/src/**`, `frontend/vite.config.ts`, `frontend/package.json` | React 19 + TypeScript + Vite SPA (`:9572`) using Zustand and `EventSource` SSE streaming. |
| **Active Agent Core** | `src/config.py`, `src/master_agent.py`, `src/discovery_agent.py`, `src/pdf_sales_agent.py`, `src/decomposition_agent.py`, `src/technical_agent.py`, `src/pricing_agent.py`, `src/synthesis_agent.py`, `src/ingest_service.py`, `src/portals/**`, `src/utils/**` | LangGraph `StateGraph` orchestration, Groq Llama-4-Scout LLM calls, BGE-M3 ChromaDB RAG, SQLite pricing, and portal scrapers. |
| **Partially Active** | `src/sales_agent.py` | `load_mock_data()` (`simulation` mode) and `run_real_scrape(url)` (`web_scrape` mode) are called by `backend/routers/jobs.py`; `run_visual_simulation()` and `run_pdf_extraction()` are used only by legacy `app.py`. |
| **CLI Setup Scripts** | `setup_sql.py`, `ingest.py` | Offline initialization scripts to rebuild `pricing_data.db` and `data/vectordb_catalogue/`. |
| **Legacy / Deprecated** | `app.py`, `data/vectordb/`, `frontend/src/App.css`, `readme.md` | Legacy Streamlit UI (`app.py`), legacy ChromaDB directory (`VECTORDB_PATH`), unused Vite starter CSS (`App.css`), and outdated README referencing non-existent `src/product_manager.py`. |
| **Unused / Experimental** | `src/scraper_agent.py`, `test_firecrawl.py` | Standalone Selenium scraper (`ScraperAgent`) and Firecrawl GeM scraping probe (`test_gem_scraping()`); neither is imported by `backend/` or `src/master_agent.py`. |

### 2.2 System Architecture Diagram

```text
+-----------------------------------------------------------------------------+
| PRESENTATION LAYER (frontend/src/ — React 19 + TypeScript + Vite :9572)     |
|                                                                             |
|  App.tsx                                                                    |
|   +-- ErrorBoundary -> DiscoveryPanel   (mode tabs, upload, portal picks)   |
|   +-- ErrorBoundary -> PipelinePanel    (6 step cards, useJobStream + 2s    |
|   |                                      polling fallback, SKU match table) |
|   +-- ErrorBoundary -> HumanReviewPanel (HITL feedback form on interrupted) |
|   +-- ErrorBoundary -> ProposalPanel    (INR quote table + draft copy)      |
|                                                                             |
|  Zustand Store: useJobStore (jobId, streamKey, status, progressPct, ...)    |
+--------------------------------------+--------------------------------------+
                                       | HTTP REST + SSE (/api/* proxy -> :9571)
                                       v
+-----------------------------------------------------------------------------+
| API & JOB ORCHESTRATION (backend/ — FastAPI + uvicorn :9571)                |
|                                                                             |
|  backend/main.py  (CORS: :9572, :5173, :3000; Win32 SelectorEventLoop fix)  |
|  backend/routers/jobs.py                                                    |
|   +-- POST /api/discover    (simulation | web_scrape | pdf | autonomous)    |
|   +-- POST /api/upload-rfp  (writes UUID PDF to data/downloads/)            |
|   +-- POST /api/jobs        (creates JobRecord, BackgroundTasks -> start)   |
|   +-- GET  /api/jobs/{id}/stream (EventSourceResponse + 15s ping)           |
|   +-- POST /api/jobs/{id}/resume (re-runs graph from entry w/ skip flags)   |
|   +-- GET  /api/jobs/{id}, /result, DELETE /api/jobs/{id}                   |
|                                                                             |
|  backend/job_manager.py                                                     |
|   +-- _jobs: dict[str, JobRecord] (in-memory store)                         |
|   +-- _executor: ThreadPoolExecutor(max_workers=4)                          |
|   +-- loop.call_soon_threadsafe() -> job.event_queue (asyncio.Queue)        |
+-------------------+--------------------------------------+------------------+
                    |                                      |
      Acquisition   |                                      | ThreadPoolExecutor
      (in /discover)|                                      | (.stream(inputs))
                    v                                      v
+------------------------------------+  +-------------------------------------+
| ACQUISITION SUBSYSTEM              |  | LANGGRAPH PIPELINE (master_agent.py)|
|                                    |  |                                     |
| - SalesAgent (mock / Selenium)     |  | discovery -> extraction -> decompose|
| - PortalRegistry (ThreadPool x4):  |  |     -> technical                    |
|   RITES, IREPS, BHEL, NTPC, GeM    |  |         |                           |
| - DiscoveryAgent (ddgs + fallback) |  |   confidence_router()               |
| - LocalPDFSalesAgent (PyPDFLoader  |  |     |-- needs_human_review=True ->  |
|   header + BOQ scan + ChatGroq)    |  |     |   human_review (pass-through; |
+-------------------+----------------+  |     |   job_manager pauses here)    |
                    |                   |     +-- needs_human_review=False -> |
                    | background ingest |         pricing -> synthesis -> END |
                    v                   +------------------+------------------+
+----------------------------------------------------------+------------------+
| STORAGE & EXTERNAL SERVICES                                                 |
|                                                                             |
| - ChromaDB (catalogue): data/vectordb_catalogue/  (BGE-M3, cosine, 800/150) |
| - ChromaDB (tenders):   data/vectordb_tenders/    (auto-ingested, <=80 pgs) |
| - SQLite:               pricing_data.db           (material + service rows) |
| - Filesystem:           data/downloads/*.pdf, data/pdfs/*.pdf, mock_rfp.json|
| - External APIs:        Groq (meta-llama/llama-4-scout-17b-16e-instruct),   |
|                         DuckDuckGo (ddgs), Government Portals               |
+-----------------------------------------------------------------------------+
```

### 2.3 Subsystem Boundaries

| Subsystem | Primary Modules | Responsibilities | External / Storage Interfaces |
|---|---|---|---|
| **Acquisition** | `src/discovery_agent.py`, `src/portals/*`, `src/sales_agent.py`, `src/pdf_sales_agent.py` | Candidate discovery, NIT PDF download, Selenium scraping, mock JSON loading, 2-pass PDF extraction. | `ddgs`, `requests`, `beautifulsoup4`, `playwright`, `selenium`, `PyPDFLoader`, `ChatGroq`, `data/downloads/`, `data/mock_rfp.json` |
| **Orchestration** | `src/master_agent.py`, `backend/job_manager.py`, `backend/routers/jobs.py` | State definition, graph routing, background thread execution, SSE queue bridging, HITL pause/resume. | `langgraph`, `fastapi`, `sse_starlette`, `asyncio` |
| **Domain Agents & RAG** | `src/decomposition_agent.py`, `src/technical_agent.py`, `src/pricing_agent.py`, `src/synthesis_agent.py`, `src/ingest_service.py` | 3-way spec splitting, BGE-M3 embedding & ChromaDB retrieval, SQLite semantic BOM pricing, proposal drafting, background PDF ingestion. | `ChatGroq`, `HuggingFaceEmbeddings`, `Chroma`, `sqlite3`, `pandas`, `tenacity` |
| **Presentation** | `frontend/src/**` | Mode selection, PDF upload, live progress cards, HITL feedback form, INR quote & draft viewer. | `react`, `react-dom`, `zustand`, browser `EventSource`, `fetch` |

---

## 3. Entry Points & Runtime Commands

> **Note:** The commands below are documented statically from repository source files and manifests (`backend/main.py`, `frontend/package.json`, `frontend/vite.config.ts`, `setup_sql.py`, `ingest.py`, `app.py`, `src/pdf_sales_agent.py`, `test_firecrawl.py`); none were executed.

### 3.1 Active Web Application

| Component | Entry Point | Command (from Source / Manifest) | Port / Binding |
|---|---|---|---|
| **FastAPI Backend** | `backend/main.py` (`app`) | `uvicorn backend.main:app --reload --port 9571` | Port `9571` (inferred from `frontend/vite.config.ts` proxy target `http://localhost:9571` and CORS `allow_origins` including `http://localhost:9572`) |
| **React Frontend (Dev)** | `frontend/index.html` -> `frontend/src/main.tsx` | `npm run dev` (runs `vite` in `frontend/`) | Port `9572` (`server.port: 9572` in `frontend/vite.config.ts`); proxies `/api` to `http://localhost:9571` |
| **Frontend Build** | `frontend/package.json` | `npm run build` (`tsc -b && vite build`) | Emits static bundle to `frontend/dist/` |
| **Frontend Lint** | `frontend/package.json` | `npm run lint` (`oxlint`) | Configured via `frontend/.oxlintrc.json` |
| **Frontend Preview** | `frontend/package.json` | `npm run preview` (`vite preview`) | Serves production build locally |

### 3.2 Database & Vector Store Initialization Scripts

| Script | Purpose | Command | Output Target |
|---|---|---|---|
| `setup_sql.py` | Drops and recreates `material_pricing` (52 rows) and `service_pricing` (11 rows) tables. | `python setup_sql.py` | `pricing_data.db` in CWD |
| `ingest.py` | Deletes and rebuilds the product catalogue vector store from `CATALOGUE_FILES` in `data/pdfs/` using `BAAI/bge-m3` cosine embeddings; runs a 2-result sanity check for `"66kV XLPE cable armoured"`. | `python ingest.py` | `data/vectordb_catalogue/` (`CATALOGUE_DB_PATH`) |

### 3.3 Legacy & Standalone CLI Entry Points

| Script | Status | Command / Invocation | Notes |
|---|---|---|---|
| `app.py` | **Legacy / Deprecated** | `streamlit run app.py` | Streamlit UI; passes `"rfp_url": "SKIP"` (unused by `AgentState`) and omits `skip_discovery`/`skip_decomposition`. |
| `src/pdf_sales_agent.py` | **CLI Helper** | `python -m src.pdf_sales_agent <path_to_pdf>` | `__main__` block instantiates `LocalPDFSalesAgent(path)` and prints `extract_rfp_data()` JSON. |
| `test_firecrawl.py` | **Experimental** | `python test_firecrawl.py` | Runs `test_gem_scraping()` against `https://bidplus.gem.gov.in/all-bids` using `FIRECRAWL_API_KEY`. |

---

## 4. Module-by-Module Technical Breakdown

### 4.1 Root Scripts & Configuration

| File | Key Symbols | Responsibilities & Cross-Module Links |
|---|---|---|
| `app.py` | Streamlit UI script | Imports `src.master_agent.app` and `src.sales_agent.SalesAgent`. Offers 3 sidebar channels (`simulation`, `real_web`, `pdf`), writes uploaded file to `temp_rfp.pdf`, calls `agent_workflow.stream(inputs)`, renders confidence metrics, and triggers `st.rerun()` with `tech_feedback_input`. |
| `ingest.py` | `documents`, `chunks`, `embedding_fn`, `db` | Imports `CATALOGUE_DB_PATH`, `PDFS_PATH`, `CATALOGUE_FILES`, `EMBEDDING_MODEL`, `EMBEDDING_DEVICE`, `CHUNK_SIZE`, `CHUNK_OVERLAP` from `src.config`. Loads only `CATALOGUE_FILES` via `PyPDFLoader`, splits via `RecursiveCharacterTextSplitter`, embeds with `HuggingFaceEmbeddings(..., normalize_embeddings=True)`, persists to `Chroma(..., collection_metadata={"hnsw:space": "cosine"})`. |
| `setup_sql.py` | `create_db()` | Uses `sqlite3.connect('pricing_data.db')`. Drops/recreates `material_pricing` and `service_pricing`, inserts 52 material SKUs and 11 service entries via `executemany('INSERT OR REPLACE ...')`. |
| `test_firecrawl.py` | `test_gem_scraping()` | Standalone script using `firecrawl.FirecrawlApp(api_key=os.environ.get("FIRECRAWL_API_KEY"))` to scrape `https://bidplus.gem.gov.in/all-bids` (`formats=['markdown']`, `waitFor: 5000`). Not imported anywhere. |
| `requirements.txt` | — | Declares 22 Python packages across AI/Orchestration, DB/Embeddings, Data Processing, Web Scraping, Discovery, API Server, and Utilities. |
| `env.example` | — | Template declaring `GOOGLE_API_KEY`, `TAVILY_API_KEY`, `APP_PASSWORD`, `LOG_LEVEL`. |
| `.gitignore` | — | Ignores `.env`, `pricing_data.db`, `data/vectordb/`, `data/downloads/`, `data/graph_checkpoints.db`, `temp_rfp.pdf`, `*.pdf` (negated for `!data/pdfs/`), `frontend/node_modules/`, `frontend/dist/`, `frontend/.vite/`. |
| `.vscode/settings.json` | — | Sets `"python.envFile": "${workspaceFolder}/.env"` and `"python.terminal.useEnvFile": true`. |
| `DOCUMENTATION.md` | — | Existing prior technical documentation in the repository root. |
| `readme.md` | — | Existing legacy README in the repository root (references Streamlit, Gemini 1.5 Flash, and non-existent `src/product_manager.py`). |
| `.dist/` | — | Empty directory present at the repository root. |

### 4.2 `src/` — Core Configuration, Orchestrator, Agents & Services

| Module | Classes / Functions / Constants | Technical Details & Imports |
|---|---|---|
| `src/__init__.py` | — | Empty package marker. |
| `src/config.py` | `ROOT`, `VECTORDB_PATH`, `CATALOGUE_DB_PATH`, `TENDERS_DB_PATH`, `PRICING_DB_PATH`, `PDFS_PATH`, `DOWNLOADS_PATH`, `CATALOGUE_FILES`, `LLM_MODEL`, `LLM_TEMPERATURE`, `EMBEDDING_MODEL`, `EMBEDDING_DEVICE`, `RAG_K`, `CHUNK_SIZE`, `CHUNK_OVERLAP`, `PDF_MAX_PAGES`, `BOQ_SEARCH_PAGES`, `PDF_TEXT_LIMIT`, `MAX_DECOMP_CHARS`, `MARGIN_MULTIPLIER`, `DEFAULT_SERVICE_FEE`, `CONFIDENCE_THRESHOLD`, `TAVILY_MAX_RESULTS`, `JINA_BASE_URL`, `PORTAL_URLS`, `APP_PASSWORD_ENV_KEY` | Resolves `ROOT = Path(__file__).parent.parent` so paths are CWD-independent. Creates `DOWNLOADS_PATH`, `CATALOGUE_DB_PATH`, and `TENDERS_DB_PATH` directories at import time. |
| `src/master_agent.py` | `AgentState(TypedDict)`, `discovery_node`, `extraction_node`, `decomposition_node`, `_to_str`, `technical_node`, `human_review_node`, `pricing_node`, `synthesis_node`, `confidence_router`, `workflow`, `app`, `NODE_PROGRESS` | Defines the 7-node LangGraph `StateGraph` compiled without a checkpointer (`workflow.compile()`). Lazy-imports node agent classes inside each node function. Calls `load_dotenv()` on import. |
| `src/discovery_agent.py` | `DiscoveryError`, `DiscoveryAgent` (`CABLE_KEYWORDS`, `KNOWN_NIT_SOURCES`, `discover()`, `run()`, `_search_tenders()`, `_download_pdf()`, `_save_pdf_response()`) | Calls `urllib3.disable_warnings(InsecureRequestWarning)`. Uses `ddgs.DDGS().text()` (max 6 results per query), filters by title keywords and domain blocklist (`youtube.com`, `wikipedia.org`, `tenderdetail`, etc.), appends 4 `KNOWN_NIT_SOURCES`, sorts `.pdf` URLs first within each group, downloads with `requests.get(..., verify=False, stream=True)` (falling back to BeautifulSoup `<a href="*.pdf">` extraction), validates `size_kb >= 5`, writes `{uuid4().hex}.pdf` to `DOWNLOADS_PATH`, and calls `src.ingest_service.ingest_pdf_to_tenders_db(str(dest), blocking=False)`. |
| `src/pdf_sales_agent.py` | `BOQ_KEYWORDS` (19 terms), `_find_boq_pages(pages, max_pages=BOQ_SEARCH_PAGES)`, `LocalPDFSalesAgent(file_path)` (`extract_rfp_data()`) | Checks `"GROQ_API_KEY" in os.environ`; initializes `ChatGroq(model=LLM_MODEL, temperature=LLM_TEMPERATURE)`. Loads PDF via `PyPDFLoader`, builds `header_text` from `all_pages[:PDF_MAX_PAGES]` (`[:PDF_TEXT_LIMIT]`) and `boq_text` from BOQ pages (`i >= PDF_MAX_PAGES`, capped at 10 pages, `[:PDF_TEXT_LIMIT]`), runs `invoke_with_retry`, parses JSON with `extract_json`, defaults `deadline` to `today + 30 days`, normalizes list/dict `technical_summary` into `raw_text`, and triggers background `ingest_pdf_to_tenders_db(self.file_path, blocking=False)`. |
| `src/decomposition_agent.py` | `DecompositionAgent` (`__init__()`, `decompose(raw_text)`) | Requires `GROQ_API_KEY`. Truncates `raw_text` to `MAX_DECOMP_CHARS` (`12000`), invokes `ChatGroq` via `invoke_with_retry`, parses JSON via `json.loads(clean_json_output(response.content))` into `material_reqs`, `testing_reqs`, `commercial_reqs`. On exception, returns `raw_text` for `material_reqs` and `testing_reqs`, and `""` for `commercial_reqs`. |
| `src/technical_agent.py` | `_get_shared_embeddings()`, `_open_chroma(path)`, `TechnicalAgent` (`__init__()`, `_retrieve_context(query)`, `_get_sku_list()`, `analyze_specs(rfp_snippet, feedback="")`) | `_get_shared_embeddings` is `@lru_cache(maxsize=1)` returning `HuggingFaceEmbeddings(model_name=EMBEDDING_MODEL, model_kwargs={"device": EMBEDDING_DEVICE}, encode_kwargs={"normalize_embeddings": True})`. Opens `CATALOGUE_DB_PATH` and `TENDERS_DB_PATH` (`_open_chroma` returns `None` if directory missing or `count() == 0`). Queries both DBs with `k=RAG_K`, deduplicates via `hash(doc.page_content[:100])`, loads all `material_pricing` rows from `PRICING_DB_PATH`, and invokes `ChatGroq` via `invoke_with_retry`. |
| `src/pricing_agent.py` | `PricingAgent(db_path=PRICING_DB_PATH)` (`_get_all_products_as_text()`, `_get_service_cost(testing_reqs)`, `calculate_quote(matched_items, testing_reqs="")`) | Requires `GROQ_API_KEY`. Queries `material_pricing` and `service_pricing` via `sqlite3` + `pandas.read_sql`. Sends full SKU catalog + `matched_items` to `ChatGroq` via `invoke_with_retry` (`extract_json`). Parses quantities (`km` -> `*1000`, rate contracts -> `qty=1, is_rate_contract=True`), applies voltage/size keyword fallback if LLM match missing, matches services by lowercase word-set intersection (`DEFAULT_SERVICE_FEE = 5000.0` if none), and multiplies `base_total` by `MARGIN_MULTIPLIER` (`1.25`). *(See §7.1 for loop indentation bug.)* |
| `src/synthesis_agent.py` | `SynthesisAgent` (`generate_proposal(rfp_data, selected_sku, final_quote, commercial_reqs="")`, `_format_tech_summary()`, `_format_pricing_table()`, `_format_fallback()`) | Requires `GROQ_API_KEY`. Uses `ChatGroq(model=LLM_MODEL, temperature=0.3)` via `invoke_with_retry` to draft a formal proposal. Formats `is_rate_contract` rows as `"Rate"`. Falls back to `_format_fallback()` template on any LLM failure. |
| `src/ingest_service.py` | `_ingested: set[str]`, `ingest_pdf_to_tenders_db(pdf_path, blocking=False)`, `_ingest_sync(pdf_path)`, `rebuild_tenders_db()` | Tracks session-ingested paths in `_ingested`. Spawns daemon `Thread` when `blocking=False`. `_ingest_sync` loads PDF via `PyPDFLoader`, caps at 80 pages (`pages[:80]`), splits with `CHUNK_SIZE`/`CHUNK_OVERLAP`, shares `_get_shared_embeddings()` from `src.technical_agent`, checks existing entries in `TENDERS_DB_PATH` via `db._collection.get(where={"source": pdf_path}, limit=1)`, and adds new chunks. |
| `src/sales_agent.py` | `SalesAgent(mock_data_path="data/mock_rfp.json")` (`_get_browser()`, `run_visual_simulation()`, `run_real_scrape(url)`, `run_pdf_extraction(file_path)`, `load_mock_data()`) | Uses Selenium `webdriver.Chrome` + `ChromeDriverManager().install()`. `load_mock_data()` reads `data/mock_rfp.json`. `run_real_scrape(url)` loads the page in visible Chrome, waits 4s, grabs up to 3000 chars of `<body>` text, and returns `rfp_data`. |
| `src/scraper_agent.py` | `CABLE_KEYWORDS`, `ScraperAgent` (`PORTAL_URLS`, `_get_driver()`, `run()`, `_scrape_portal()`, `_search_and_download()`, `_scan_homepage()`, `_pick_and_download()`, `_download_nit()`) | **Unused legacy** Selenium scraper targeting `eprocure` and `etenders`. Searches or scores `DirectLink`/table anchors, clicks NIT links, polls `DOWNLOADS_PATH` up to 45s excluding `.crdownload` files, or falls back to `requests.get`. |

### 4.3 `src/portals/` — Concurrent Portal Scrapers

| Module | Symbols | Implementation Details |
|---|---|---|
| `src/portals/__init__.py` | — | Comment-only package marker. |
| `src/portals/base.py` | `CABLE_KEYWORDS` (15 terms), `BasePortalScraper(ABC)` | Abstract methods: `discover(keywords=None) -> list[dict]` and `download_nit(tender) -> str \| None`. Concrete helpers: `_save_pdf(response, source_url)` (writes UUID PDF to `DOWNLOADS_PATH`, rejects `< 5 KB`), `_download_url(url)` (`requests.get` without `verify=False`), `score_relevance(text)` (keyword hit count). |
| `src/portals/psu_scraper.py` | `RITESScraper`, `IREPSScraper`, `BHELScraper`, `NTPCScraper` | **RITES (`rites`):** returns static `KNOWN_PDFS` (`score=5`), downloads via `_download_url`. **IREPS (`ireps`):** uses Playwright stealth (`navigator.webdriver = undefined`) on `FrontEndAdvancedSearch`, regex-matches `viewNitPdf_\d+\.pdf`, falls back to `KNOWN_PDFS`, downloads via `_download_url`. **BHEL (`bhel`):** Playwright scan of `eprocurebhel.co.in/nicgep/app` (`[:5]`), `download_nit` either calls `_download_url` for `.pdf` or clicks `NIT`/`Download`/`a[href$='.pdf']` with `page.expect_download` saving `download.suggested_filename` into `DOWNLOADS_PATH`. **NTPC (`ntpc`):** Playwright scan of `eprocurentpc.nic.in/nicgep/app` (`[:5]`), `download_nit` downloads only if URL ends with `.pdf`. |
| `src/portals/gem_scraper.py` | `GEM_SEARCH_URL`, `GEM_BID_DETAIL`, `GeMMScraper` | **GeM (`gem`):** Playwright (`wait_until="networkidle"`) on `bidplus.gem.gov.in/all-bids?searchedText=cable+wire`, extracts up to 10 `GEM/\d{4}/[BRA]/\d+` bid numbers. `download_nit()` always returns `None` because GeM bids do not expose NIT PDFs. |
| `src/portals/registry.py` | `PORTAL_REGISTRY`, `PortalRegistry(portals=None)` (`discover_and_download(keywords=None)`), `get_available_portals()` | `PORTAL_REGISTRY` maps `rites`, `ireps`, `bhel`, `ntpc`, `gem`. Runs `scraper.discover(keywords)` concurrently using `ThreadPoolExecutor(max_workers=4)` with `as_completed(futures, timeout=60)`, sorts all tenders descending by `score`, and tries `scraper.download_nit()` on the top 5 until one returns a file path. |

### 4.4 `src/utils/` — Shared Utilities

| Module | Symbols | Implementation Details |
|---|---|---|
| `src/utils/__init__.py` | — | Empty package marker. |
| `src/utils/json_utils.py` | `clean_json_output(llm_response_str)`, `extract_json(text)` | `clean_json_output` strips `<think>...</think>` blocks and markdown code fences (` ```json `, ` ```lang `, ` ``` `). `extract_json` tries `json.loads(cleaned)`, then regex `\[.*?\]`, then `\{.*?\}`, else raises `json.JSONDecodeError`. |
| `src/utils/logging_config.py` | `setup_logging(level="INFO")` | Calls `logging.basicConfig(..., stream=sys.stdout, force=True)` with timestamp/level/name/message format; suppresses `chromadb`, `httpx`, `httpcore`, `urllib3`, `selenium`, `hpack` to `WARNING`. |
| `src/utils/retry.py` | `_RETRYABLE`, `invoke_with_retry(chain, inputs)` | Uses `tenacity.retry` (`stop_after_attempt(3)`, `wait_exponential(multiplier=1, min=2, max=10)`, `before_sleep_log`, `reraise=True`). *(See §7.2 for `_RETRYABLE` exception scope nuance.)* |

### 4.5 `backend/` — FastAPI Server, Job Manager & Routers

| Module | Symbols | Implementation Details |
|---|---|---|
| `backend/__init__.py` | — | Empty package marker. |
| `backend/main.py` | `app`, `health()` | Sets `asyncio.WindowsSelectorEventLoopPolicy()` when `sys.platform == "win32"`. Calls `setup_logging()`. Configures `CORSMiddleware` for `http://localhost:9572`, `http://localhost:5173`, `http://localhost:3000`. Mounts `backend.routers.jobs.router` under `/api` and exposes `GET /api/health`. |
| `backend/models.py` | `AcquisitionMode`, `JobStatus`, `DiscoverRequest`, `CreateJobRequest`, `ResumeRequest`, `SkuMatch`, `LineItem`, `Quote`, `UploadRfpResponse`, `TenderCandidate`, `DiscoverResponse`, `JobStatusResponse`, `ProposalResult` | Pydantic v2 schemas. `AcquisitionMode`: `simulation`, `web_scrape`, `pdf`, `autonomous`. `JobStatus`: `pending`, `running`, `interrupted`, `complete`, `failed`. |
| `backend/job_manager.py` | `_executor`, `_jobs`, `JobRecord`, `create_job()`, `get_job()`, `start_pipeline()`, `_put_event()`, `_base_inputs()`, `_process_node()`, `_run_graph_sync()`, `resume_pipeline()`, `_run_resume_sync()` | Manages in-memory `_jobs: dict[str, JobRecord]`, bridges synchronous `agent_workflow.stream()` running on `ThreadPoolExecutor(max_workers=4)` to `job.event_queue` (`asyncio.Queue`) via `job.loop.call_soon_threadsafe`. |
| `backend/routers/__init__.py` | — | Empty package marker. |
| `backend/routers/jobs.py` | `router`, `discover()`, `upload_rfp()`, `create_job_endpoint()`, `get_job_status()`, `stream_job()`, `resume_job()`, `get_result()`, `cancel_job()`, `_get_or_404()`, `_job_to_response()` | Implements all `/api/discover`, `/api/upload-rfp`, and `/api/jobs*` endpoints including SSE `EventSourceResponse` streaming with 15s `ping` keepalive. |

### 4.6 `frontend/` — React 19 + TypeScript + Vite SPA

| File | Symbols / Configuration | Responsibilities & Linkages |
|---|---|---|
| `frontend/package.json` | Scripts (`dev`, `build`, `lint`, `preview`), `dependencies`, `devDependencies` | React 19.2.7 + React DOM 19.2.7 + Zustand 5.0.14; Vite 8.1.1, TypeScript ~6.0.2, Oxlint 1.71.0, Tailwind CSS 4.3.2. |
| `frontend/package-lock.json` | Lockfile | Exact resolved npm dependency tree for `frontend/`. |
| `frontend/vite.config.ts` | `defineConfig` | Dev server on port `9572`; proxies `/api` to `http://localhost:9571` (`changeOrigin: true`). |
| `frontend/tsconfig.json`, `frontend/tsconfig.app.json`, `frontend/tsconfig.node.json` | TypeScript project references | `frontend/tsconfig.json` references both sub-configs. `frontend/tsconfig.app.json` (`src/`) sets `target: "es2023"`, `module: "esnext"`, `moduleResolution: "bundler"`, `jsx: "react-jsx"`, and strict lint flags (`noUnusedLocals`, `noUnusedParameters`, `erasableSyntaxOnly`, `verbatimModuleSyntax`, `noFallthroughCasesInSwitch`). `frontend/tsconfig.node.json` (`vite.config.ts`) uses `target: "es2023"`, `lib: ["ES2023"]`, `module: "nodenext"` (without `moduleResolution: "bundler"` or `jsx`), and the same strict lint flags. |
| `frontend/.oxlintrc.json` | Oxlint rules | Plugins `["react", "typescript", "oxc"]`; errors on `react/rules-of-hooks`, warns on `react/only-export-components`. |
| `frontend/.gitignore` | Git ignore rules | Excludes frontend logs, `node_modules`, `dist`, `dist-ssr`, `*.local`, and editor files. |
| `frontend/README.md` | Template documentation | Default React + TypeScript + Vite + Oxlint template README. |
| `frontend/index.html` | `#root` | Loads `/src/main.tsx`. |
| `frontend/public/favicon.svg`, `frontend/public/icons.svg` | Public static assets | Vite template SVG favicon and icon sprite served from `/`. |
| `frontend/src/assets/hero.png`, `frontend/src/assets/react.svg`, `frontend/src/assets/vite.svg` | Template source assets | Unused Vite starter image/SVG assets retained in `frontend/src/assets/`. |
| `frontend/src/main.tsx` | `createRoot` | Mounts `<StrictMode><App /></StrictMode>` and imports `./index.css`. |
| `frontend/src/index.css` | Global CSS reset | Dark slate background (`#0f172a`), text `#e2e8f0`, `system-ui` font. |
| `frontend/src/App.css` | Unused template CSS | Default Vite starter styles; not imported anywhere. |
| `frontend/src/App.tsx` | `App()` | Renders header and 4 panels (`DiscoveryPanel`, `PipelinePanel`, `HumanReviewPanel`, `ProposalPanel`), each wrapped in `ErrorBoundary`. |
| `frontend/src/api/types.ts` | `AcquisitionMode`, `JobStatus`, `SkuMatch`, `LineItem`, `Quote`, `JobStatusResponse`, `DiscoverRequest`, `TenderCandidate`, `DiscoverResponse`, `CreateJobRequest`, `ResumeRequest` | TypeScript interfaces mirroring `backend/models.py`. |
| `frontend/src/api/client.ts` | `BASE = '/api'`, `api` (`health`, `discover`, `uploadRfp`, `createJob`, `getJob`, `resumeJob`, `getResult`, `cancelJob`) | Typed `fetch` wrapper for all backend routes. |
| `frontend/src/store/jobStore.ts` | `JobState`, `useJobStore` | Zustand store holding `jobId`, `streamKey`, `status`, `progressPct`, `currentNode`, `rfpData`, `candidates`, `selectedSku`, `finalQuote`, `draftResponse`, `lowConfidenceItems`, `error`, plus `setJobId`, `setJobState`, `triggerReconnect`, `reset`. |
| `frontend/src/hooks/useJobStream.ts` | `useJobStream()` | Opens `EventSource('/api/jobs/${jobId}/stream')` whenever `[jobId, streamKey, setJobState]` changes; handles `node_start`, `node_complete`, `interrupted`, `complete`, `error`. |
| `frontend/src/components/ErrorBoundary.tsx` | `ErrorBoundary` | Class error boundary catching panel render exceptions and providing a `Retry` reset button. |
| `frontend/src/components/discovery/DiscoveryPanel.tsx` | `PORTALS`, `RfpSummaryCard`, `InfoRow`, `DiscoveryPanel` | Mode tabs (`simulation`, `autonomous`, `pdf`, `web_scrape`), portal checkboxes (default `['rites', 'ireps']`), file input / URL input, orchestrates `uploadRfp` -> `discover` -> `createJob`, renders extracted summary and collapsible candidate list. |
| `frontend/src/components/pipeline/PipelinePanel.tsx` | `NODES` (6 nodes), `NODE_PCT`, `ConfidenceBadge`, `PipelinePanel` | Subscribes to `useJobStream()`, runs 2s `api.getJob` polling fallback, displays progress bar, 6 step cards, and technical SKU match table. |
| `frontend/src/components/hitl/HumanReviewPanel.tsx` | `HumanReviewPanel` | Renders when `status === 'interrupted' && jobId`. Lists `lowConfidenceItems`, accepts feedback, calls `api.resumeJob`, calls `triggerReconnect()`, and starts a 2s polling fallback (120s max). |
| `frontend/src/components/proposal/ProposalPanel.tsx` | `fmt()`, `ProposalPanel` | Renders when `status === 'complete'`. Displays INR (`en-IN`) BOM cost summary table (`Rate` if `is_rate_contract`), read-only `draftResponse` textarea, and `Copy Text` clipboard button. |

---

## 5. Data Flow & State Lifecycles

### 5.1 Acquisition / Discovery Flow (`POST /api/discover` & `POST /api/upload-rfp`)

`DiscoveryPanel.tsx` invokes `POST /api/upload-rfp` (for `pdf` mode) followed by `POST /api/discover` across 4 `AcquisitionMode` paths in `backend/routers/jobs.py`:

| `mode` | Required Input | Backend Execution Path | Output |
|---|---|---|---|
| `simulation` | None | `SalesAgent().load_mock_data()` reads `data/mock_rfp.json` via `loop.run_in_executor`. | `DiscoverResponse(rfp_data=..., candidates=[])` |
| `web_scrape` | `url` (HTTP 400 if missing) | `SalesAgent().run_real_scrape(body.url)` opens Selenium Chrome, waits 4s, extracts `driver.title` and `body.text[:3000]`. | `DiscoverResponse(rfp_data=..., candidates=[])` |
| `pdf` | `file_id` (from `POST /api/upload-rfp`, which saves `data/downloads/{uuid4().hex}.pdf`) | `LocalPDFSalesAgent(DOWNLOADS_PATH / f"{file_id}.pdf").extract_rfp_data()` extracts header + BOQ via `ChatGroq` and triggers background tender ingest. | `DiscoverResponse(rfp_data=..., candidates=[])` |
| `autonomous` | `portals` (defaults to `["rites", "ireps", "ntpc", "gem"]` if omitted/falsy) | **Step 1 (Candidates):** `DiscoveryAgent().discover(portals)` -> takes top 10 (`raw_candidates[:10]`), scores each against `src.portals.base.CABLE_KEYWORDS`, adds `+2` if `"nit"`, `"tender"`, `"supply of cable"`, or `"notice inviting"` appears in `title + content`, subtracts `1` if `"technical specification"`, `"spec sheet"`, or `"datasheet"` appears, sorts descending, marks `is_best=(i == 0)`.<br>**Step 2 (Download & Validate):** Calls `PortalRegistry(portals=portals).discover_and_download()`. If `None` or exception, falls back to `DiscoveryAgent().run(portals)`. Extracts via `LocalPDFSalesAgent(pdf_path).extract_rfp_data()`. Validates that `(raw_text + " " + title).lower()` contains at least one of `["cable", "wire", "conductor", "wiring", "xlpe", "armoured", "kv"]` (otherwise returns `DiscoverResponse(rfp_data={}, error=...)`). | `DiscoverResponse(rfp_data=..., candidates=[...])` |

### 5.2 FastAPI Endpoint Contracts

| Method & Path | Request Model / Body | Response Model / Stream | Behavior & Error Codes |
|---|---|---|---|
| `GET /api/health` | — | `{"status": "ok", "version": "1.0.0"}` | Liveness check (`backend/main.py`). |
| `POST /api/upload-rfp` | `multipart/form-data` (`file: UploadFile`) | `UploadRfpResponse` (`{file_id, filename}`) | Writes raw bytes to `DOWNLOADS_PATH/{file_id}.pdf`. |
| `POST /api/discover` | `DiscoverRequest` (`{mode, url?, file_id?, portals?}`) | `DiscoverResponse` (`{rfp_data, candidates, error?}`) | Runs acquisition for `mode`; `400` if `url`/`file_id` missing or unknown mode. |
| `POST /api/jobs` | `CreateJobRequest` (`{rfp_data, mode, technical_feedback=""}) | `JobStatusResponse` | Calls `create_job()`, schedules `start_pipeline(job)` on `BackgroundTasks`. |
| `GET /api/jobs/{job_id}` | Path: `job_id` | `JobStatusResponse` | Returns current job snapshot; `404` if unknown. |
| `GET /api/jobs/{job_id}/stream` | Path: `job_id` | `EventSourceResponse` (SSE) | Streams events from `job.event_queue` with 1s `wait_for` timeout and 15s `ping`; `404` if unknown. |
| `POST /api/jobs/{job_id}/resume` | `ResumeRequest` (`{technical_feedback}`) | `JobStatusResponse` | Requires `job.status == "interrupted"` (else `400`); sets `job.technical_feedback` and launches `asyncio.create_task(resume_pipeline(job))`. |
| `GET /api/jobs/{job_id}/result` | Path: `job_id` | `ProposalResult` (`{job_id, draft_response, final_quote, selected_sku, rfp_data}`) | Requires `job.status == "complete"` (else `400`). |
| `DELETE /api/jobs/{job_id}` | Path: `job_id` | `{"cancelled": True}` | Cancels `job.task` if not done, sets `status = "failed"`, `error = "Cancelled by user"`; `404` if unknown. |

### 5.3 LangGraph State & Node Pipeline (`src/master_agent.py`)

#### `AgentState` (`TypedDict` — 14 Keys)

| Group | Keys & Types | Purpose |
|---|---|---|
| **Control & Discovery** | `portal_names: List[str]`, `pdf_path: str`, `skip_discovery: bool`, `skip_decomposition: bool` | Controls portal selection, PDF input path, and node skip flags. |
| **Extraction** | `rfp_data: dict` | Extracted tender metadata (`rfp_id`, `title`, `authority`, `deadline`, `source_url`, `raw_text`, plus `_technical_reqs`/`_testing_reqs`/`_commercial_reqs` cached by `job_manager.py`). |
| **Decomposition** | `technical_reqs: str`, `testing_reqs: str`, `commercial_reqs: str` | 3-way split produced by `DecompositionAgent` (stringified via `_to_str()`). |
| **Technical** | `selected_sku: List[dict]`, `needs_human_review: bool` | Matched SKU dicts (`rfp_item_name`, `selected_sku`, `quantity`, `confidence`, `reason`) and HITL flag. |
| **Pricing & Synthesis** | `final_quote: dict`, `draft_response: str` | BOM quote dict and final Markdown/text bid proposal. |
| **Human Feedback** | `technical_feedback: str`, `human_review_notes: str` | Engineer feedback injected into `TechnicalAgent.analyze_specs()` (`human_review_notes` is initialized in `_base_inputs` and unused by nodes). |

#### Graph Topology & `NODE_PROGRESS`

```text
[ENTRY: discovery] (10%)
   |-- if skip_discovery or pdf_path: returns {}
   v
[extraction] (25%)
   |-- if rfp_data.get("title"): returns {}
   v
[decompose] (40%)
   |-- if skip_decomposition: returns {}
   v
[technical] (60%)
   |-- if len(technical_reqs.strip()) < 20: falls back to rfp_data["raw_text"]
   |-- parses JSON array; parse failure -> fallback item with confidence=0
   |-- needs_human_review = any((item.get("confidence") or 0) < CONFIDENCE_THRESHOLD [70])
   v
[confidence_router(state)]
   |-- needs_human_review == True  --> [human_review] (65%) (pass-through {}) --+
   |-- needs_human_review == False --------------------------------------------+
                                                                               v
                                                                        [pricing] (80%)
                                                                           |-- filters selected_sku where sku != "" and confidence != 0
                                                                           |-- deduplicates by selected_sku keeping highest confidence
                                                                           |-- falls back to all_items if filtered list is empty
                                                                           v
                                                                        [synthesis] (100%)
                                                                           v
                                                                         [END]
```

`NODE_PROGRESS` mapping in `src/master_agent.py`:
- `discovery`: `10`, `extraction`: `25`, `decompose`: `40`, `technical`: `60`, `human_review`: `65`, `pricing`: `80`, `synthesis`: `100`.

### 5.4 FastAPI Job Lifecycle, SSE Streaming & HITL Pause/Resume

#### Job Status Lifecycle

```text
create_job() -> "pending"
                  |
                  v  (start_pipeline)
               "running"
                  |
                  +---> (all confidence >= 70) ------------------> "complete"
                  |
                  +---> (exception or DELETE /api/jobs/{id}) ----> "failed"
                  |
                  +---> (needs_human_review after technical) ----> "interrupted"
                                                                      |
                                           (POST /resume)             v
                                                                  "running"
                                                                      |
                                                                      +--> "complete" / "failed"
```

#### Thread-to-Async SSE Bridge (`backend/job_manager.py` & `backend/routers/jobs.py`)

1. `start_pipeline(job)` captures `job.loop = asyncio.get_event_loop()` and schedules `_run_graph_sync(job)` on `_executor` (`ThreadPoolExecutor(max_workers=4)`).
2. Inside the worker thread, `_run_graph_sync` iterates `for output in agent_workflow.stream(inputs):` and calls `_process_node(job, node_name, state_delta)`.
3. `_put_event()` posts events into `job.event_queue` (`asyncio.Queue`) via `job.loop.call_soon_threadsafe(job.event_queue.put_nowait, {"event": event_type, "data": json.dumps(data)})`.
4. `stream_job` awaits `job.event_queue.get()` with a `1.0`s timeout; after `15` consecutive timeouts (`ping_interval = 15`), it yields an SSE `ping` event (`{"ts": <unix_int>}`).
5. In the `finally` block of `_run_graph_sync` / `_run_resume_sync`, `None` is pushed to `event_queue`. In `stream_job`, `None` terminates the generator only when `job.status not in ('interrupted',)` (keeping the stream alive during HITL review until `complete` or `failed`).

#### Exact SSE Event Types & Payloads

| Event Name | Emitter Condition | JSON `data` Payload |
|---|---|---|
| `node_start` | Beginning of `_process_node()` for each completed graph step | `{"node": "<node_name>", "message": "Agent '<node_name>' running..."}` |
| `node_complete` | End of `_process_node()` | `{"node": "<node_name>", "progress_pct": <int>, "payload": <dict>}` where `payload` is `{"selected_sku": [...]}` for `technical`, `{"final_quote": {...}}` for `pricing`, and `{}` otherwise. |
| `interrupted` | Immediately after `technical` node when `job.needs_human_review` is `True` | `{"message": "Low-confidence matches require human review", "low_confidence_items": [<items with (confidence or 100) < 70>]}` |
| `complete` | After `agent_workflow.stream()` finishes without interrupt | `{"job_id": "<uuid>", "draft_response": "<text>"}` |
| `error` | On exception in `_run_graph_sync` or `_run_resume_sync` | `{"message": "<err>", "node": "<current_node>"}` |
| `ping` | Every 15s idle in `stream_job` | `{"ts": <epoch_seconds>}` |

#### How HITL Pause & Resume Actually Works

- `src/master_agent.py` compiles `workflow.compile()` **with no LangGraph checkpointer**.
- `human_review_node` is a pass-through returning `{}`.
- **Pause:** In `_run_graph_sync()`, right after `_process_node(job, "technical", state_delta)`, `job_manager.py` checks `if node_name == "technical" and job.needs_human_review:`. If true, it sets `job.status = "interrupted"`, emits the `interrupted` SSE event, and `return`s from `_run_graph_sync()` — stopping execution before `human_review` or `pricing` runs.
- **Resume:** `POST /api/jobs/{job_id}/resume` stores `body.technical_feedback` on `job.technical_feedback` and launches `resume_pipeline(job)`. `resume_pipeline` sets `job.status = "running"`, `job.needs_human_review = False`, `job.progress_pct = 40`, and runs `_run_resume_sync(job)`.
- `_run_resume_sync(job)` **re-runs `agent_workflow.stream(inputs)` from the entry point** with:
  - `skip_discovery = True` and `skip_decomposition = True` (inherited/overridden over `_base_inputs(job)`)
  - Pre-populated `technical_reqs`, `testing_reqs`, `commercial_reqs` restored from `job.rfp_data["_technical_reqs"]`, `["_testing_reqs"]`, `["_commercial_reqs"]` (cached during the initial `decompose` step in `_process_node`, falling back to `raw_text` for technical/testing)
  - The new `technical_feedback`
  - Inside the stream loop, `_run_resume_sync` skips emitting/updating for `node_name in ("discovery", "extraction", "decompose")`, then processes `technical`, `human_review` (if `confidence < 70` again — note `_run_resume_sync` does **not** interrupt a second time; it continues to `pricing` and `synthesis`), `pricing`, and `synthesis`.

### 5.5 Frontend State & Streaming Lifecycle

- **Zustand Store (`frontend/src/store/jobStore.ts`):** Holds `jobId`, `streamKey`, `status` (`'idle' | JobStatus`), `progressPct`, `currentNode`, `rfpData`, `candidates`, `selectedSku`, `finalQuote`, `draftResponse`, `lowConfidenceItems`, `error`. Calling `reset()` resets job execution state while **preserving `rfpData` and `candidates`**.
- **SSE Hook (`frontend/src/hooks/useJobStream.ts`):** Opens `new EventSource('/api/jobs/' + jobId + '/stream')` in a `useEffect` keyed on `[jobId, streamKey, setJobState]`. Updates store on `node_start`, `node_complete`, `interrupted`, `complete`, and `error`. On `es.onerror`, it closes the `EventSource` **without** setting `status: 'failed'`, allowing the polling fallback to determine true backend status.
- **Polling Fallbacks:**
  - `PipelinePanel.tsx` polls `api.getJob(jobId)` every `2000` ms while `jobId` is set and `status` is not `'complete'`, `'interrupted'`, or `'idle'`. When `complete`, it fetches `api.getResult(jobId)`.
  - `HumanReviewPanel.tsx` on resume waits `300` ms, calls `triggerReconnect()` (incrementing `streamKey` to open a new `EventSource`), and starts a `2000` ms `api.getJob` polling interval capped at `120000` ms (2 minutes).

### 5.6 RAG Ingestion & Retrieval Flow

1. **Catalogue Build (`ingest.py`):** Deletes `CATALOGUE_DB_PATH` (`data/vectordb_catalogue`), loads only `CATALOGUE_FILES` (`Standard_Catalogue_Cables.pdf`, `Wires-Wiring-Catalogue.pdf`) from `data/pdfs/` via `PyPDFLoader`, splits with `RecursiveCharacterTextSplitter(chunk_size=800, chunk_overlap=150, separators=["\n\n", "\n", " ", ""])`, embeds via `BAAI/bge-m3` (`normalize_embeddings=True`), and writes to ChromaDB (`hnsw:space: cosine`).
2. **Tender Auto-Ingest (`src/ingest_service.py`):** Called with `blocking=False` (daemon thread) by `DiscoveryAgent._save_pdf_response()` and `LocalPDFSalesAgent.extract_rfp_data()`. Skips paths in session `_ingested` set; loads up to `80` pages (`pages[:80]`), splits with `CHUNK_SIZE=800` / `CHUNK_OVERLAP=150`, reuses `_get_shared_embeddings()` singleton, checks `db._collection.get(where={"source": pdf_path}, limit=1)` to avoid duplicate persistence, and adds chunks to `TENDERS_DB_PATH` (`data/vectordb_tenders`).
3. **Retrieval (`src/technical_agent.py`):** `_get_shared_embeddings()` caches the `BAAI/bge-m3` `HuggingFaceEmbeddings` instance via `@lru_cache(maxsize=1)`. `TechnicalAgent._retrieve_context(query)` searches `catalogue_db` first (`k=RAG_K=10`) and `tenders_db` second (`k=10`), deduplicating chunks by `hash(doc.page_content[:100])`, and injects the joined context + SQLite `material_pricing` SKU list + `feedback` into the `ChatGroq` matching prompt.

### 5.7 SQLite Pricing Lookup & Calculation (`setup_sql.py` & `src/pricing_agent.py`)

1. **Catalog Loading:** `_get_all_products_as_text()` reads `sku_id, description, unit_price` from `material_pricing` in `pricing_data.db` via `pandas.read_sql` and sends the full list to `ChatGroq` alongside `matched_items` to obtain `[{"rfp_item_index", "matched_sku_id", "matched_description", "unit_price"}]`.
2. **Quantity & Rate Contract Parsing:** For each item, `None` or `qty_str` in `("null", "none", "not specified", "", "rate contract", "as per boq")` sets `qty = 1` and `is_rate_contract = True`. Otherwise regex `[\d.]+` extracts numeric quantity; if `'km'` is in `qty_str`, multiplies by `1000` (converting km to meters), clamped to `max(1, int(num))`.
3. **Fallback Estimation:** If no semantic `match` exists for `rfp_item_index`, checks `selected_sku.lower()` for cable keywords (`"cable"`, `"wire"`, `"conductor"`, `"xlpe"`, `"armoured"`, `"kv"`). If present, assigns heuristic unit prices (`66kv` -> `22000.0`, `33kv` -> `15500.0`, `11kv` -> `6800.0`, `400` + `sq`/`mm` -> `890.0`, else `100.0`); otherwise `price = 0.0`. *(Note: see §7.1 regarding the loop indentation bug affecting accumulation of `line_items` and `total_material_cost`.)*
4. **Service Cost & Margin:** `_get_service_cost(testing_reqs)` splits `testing_reqs.lower()` into words and checks set intersection (`svc_words & req_words`) against every row in `service_pricing`. Sums matched `cost` values, or falls back to `DEFAULT_SERVICE_FEE = 5000.0`. Computes `base_total = total_material_cost + service_cost`, `final_total = base_total * MARGIN_MULTIPLIER` (`1.25`), and `margin_amount = final_total - base_total`.

---

## 6. Dependencies, Environment Variables & Data Assets

### 6.1 Python Dependencies

#### Declared in `requirements.txt` (22 Packages)

| Category | Packages |
|---|---|
| **AI & Orchestration** | `langchain>=0.3.0`, `langchain-community>=0.3.0`, `langchain-google-genai>=2.0.0`, `langgraph>=0.2.50`, `langchain-core>=0.3.0`, `langchain-text-splitters>=0.3.0` |
| **Database & Embeddings** | `chromadb>=0.5.0`, `langchain-huggingface>=0.1.0`, `sentence-transformers>=3.0.0` |
| **Data Processing** | `pandas>=2.1.0`, `pypdf>=4.0.0` |
| **Web Scraping** | `selenium>=4.18.0`, `webdriver-manager>=4.0.0`, `requests>=2.31.0`, `beautifulsoup4>=4.12.0` |
| **Discovery** | `ddgs>=7.0.0` |
| **API Server** | `fastapi>=0.111.0`, `uvicorn[standard]>=0.29.0`, `python-multipart>=0.0.9`, `sse-starlette>=1.8.2` |
| **Utilities** | `python-dotenv>=1.0.0`, `tenacity>=8.2.0` |

#### Undeclared Runtime Imports (Imported in Code, Missing from `requirements.txt`)

| Imported Package | Where Imported | Purpose |
|---|---|---|
| `langchain-groq` (`langchain_groq.ChatGroq`) | `src/pdf_sales_agent.py`, `src/decomposition_agent.py`, `src/technical_agent.py`, `src/pricing_agent.py`, `src/synthesis_agent.py` | Active LLM provider for all 5 LLM agents. |
| `langchain-chroma` (`langchain_chroma.Chroma`) | `ingest.py`, `src/technical_agent.py`, `src/ingest_service.py` | LangChain Chroma vector store wrapper. |
| `playwright` (`playwright.sync_api`) | `src/portals/psu_scraper.py`, `src/portals/gem_scraper.py` | Lazy-imported inside `IREPSScraper`, `BHELScraper`, `NTPCScraper`, and `GeMMScraper`. |
| `firecrawl` (`firecrawl.FirecrawlApp`) | `test_firecrawl.py` | Standalone GeM scraping test script. |
| `streamlit` | `app.py` | Legacy Streamlit UI entrypoint. |

### 6.2 Node Dependencies (`frontend/package.json`)

| Dependency Type | Packages |
|---|---|
| **`dependencies`** | `react@^19.2.7`, `react-dom@^19.2.7`, `zustand@^5.0.14` |
| **`devDependencies`** | `@types/node@^24.13.2`, `@types/react@^19.2.17`, `@types/react-dom@^19.2.3`, `@vitejs/plugin-react@^6.0.3`, `autoprefixer@^10.5.2`, `oxlint@^1.71.0`, `postcss@^8.5.16`, `tailwindcss@^4.3.2`, `typescript@~6.0.2`, `vite@^8.1.1` |

### 6.3 Environment Variables

> **Security Note:** `.env` was not read. Keys below are documented strictly from `env.example`, `src/config.py`, and `os.environ` references in source code.

| Variable Name | In `env.example` | Checked / Used in Code | Purpose & Behavior |
|---|---|---|---|
| `GROQ_API_KEY` | **No** | **Yes** (`src/pdf_sales_agent.py`, `src/decomposition_agent.py`, `src/technical_agent.py`, `src/pricing_agent.py`, `src/synthesis_agent.py`) | **Required** at runtime. Each of the 5 agents raises `ValueError` if missing from `os.environ`. |
| `GOOGLE_API_KEY` | Yes | No | Legacy Gemini key from earlier version (`langchain-google-genai` in `requirements.txt`); not checked by active agents. |
| `TAVILY_API_KEY` | Yes | No | Listed in `env.example`; `DiscoveryAgent` uses DuckDuckGo (`ddgs`) instead of Tavily. |
| `APP_PASSWORD` | Yes | Referenced as key name `APP_PASSWORD_ENV_KEY = "APP_PASSWORD"` in `src/config.py` | Intended auth gate key; not enforced in any FastAPI middleware or route. |
| `LOG_LEVEL` | Yes (`INFO`) | Not directly read (`setup_logging(level="INFO")` uses default `"INFO"`) | Intended log verbosity setting. |
| `FIRECRAWL_API_KEY` | No | `test_firecrawl.py` (`os.environ.get("FIRECRAWL_API_KEY")`) | Used only by standalone `test_firecrawl.py`. |

### 6.4 Central Configuration Constants (`src/config.py`)

| Constant | Value | Used By |
|---|---|---|
| `ROOT` | `Path(__file__).parent.parent` | All path constants in `src/config.py` |
| `VECTORDB_PATH` | `str(ROOT / "data" / "vectordb")` | Legacy ChromaDB path (kept for migration reference) |
| `CATALOGUE_DB_PATH` | `str(ROOT / "data" / "vectordb_catalogue")` | `ingest.py`, `src/technical_agent.py` |
| `TENDERS_DB_PATH` | `str(ROOT / "data" / "vectordb_tenders")` | `src/technical_agent.py`, `src/ingest_service.py` |
| `PRICING_DB_PATH` | `str(ROOT / "pricing_data.db")` | `src/technical_agent.py`, `src/pricing_agent.py` |
| `PDFS_PATH` | `str(ROOT / "data" / "pdfs")` | `ingest.py` |
| `DOWNLOADS_PATH` | `str(ROOT / "data" / "downloads")` | `backend/routers/jobs.py`, `src/discovery_agent.py`, `src/portals/base.py`, `src/portals/psu_scraper.py`, `src/ingest_service.py`, `src/scraper_agent.py` |
| `CATALOGUE_FILES` | `["Standard_Catalogue_Cables.pdf", "Wires-Wiring-Catalogue.pdf"]` | `ingest.py` |
| `LLM_MODEL` | `"meta-llama/llama-4-scout-17b-16e-instruct"` | All 5 Groq LLM agents |
| `LLM_TEMPERATURE` | `0` | `LocalPDFSalesAgent`, `DecompositionAgent`, `TechnicalAgent`, `PricingAgent` (`SynthesisAgent` overrides to `0.3`) |
| `EMBEDDING_MODEL` | `"BAAI/bge-m3"` | `ingest.py`, `src/technical_agent.py` |
| `EMBEDDING_DEVICE` | `"cpu"` | `ingest.py`, `src/technical_agent.py` |
| `RAG_K` | `10` | `src/technical_agent.py` |
| `CHUNK_SIZE` | `800` | `ingest.py`, `src/ingest_service.py` |
| `CHUNK_OVERLAP` | `150` | `ingest.py`, `src/ingest_service.py` |
| `PDF_MAX_PAGES` | `5` | `src/pdf_sales_agent.py` |
| `BOQ_SEARCH_PAGES` | `50` | `src/pdf_sales_agent.py` |
| `PDF_TEXT_LIMIT` | `12000` | `src/pdf_sales_agent.py` |
| `MAX_DECOMP_CHARS` | `12000` | `src/decomposition_agent.py` |
| `MARGIN_MULTIPLIER` | `1.25` | `src/pricing_agent.py` |
| `DEFAULT_SERVICE_FEE` | `5000.0` | `src/pricing_agent.py` |
| `CONFIDENCE_THRESHOLD` | `70` | `src/master_agent.py` (note: `backend/job_manager.py` and `PipelinePanel.tsx` also hardcode `70`) |
| `TAVILY_MAX_RESULTS` | `10` | Imported in `src/discovery_agent.py` (unused in DDG query which passes `max_results=6`) |
| `JINA_BASE_URL` | `"https://r.jina.ai/"` | Config constant (currently unreferenced by agents) |
| `PORTAL_URLS` | `{"eprocure": ..., "etenders": ..., "gem": ...}` | `src/master_agent.py`, `src/discovery_agent.py`, `src/scraper_agent.py` |
| `APP_PASSWORD_ENV_KEY` | `"APP_PASSWORD"` | Config constant (currently unwired) |

### 6.5 SQLite Schema (`pricing_data.db` via `setup_sql.py`) & `data/` Layout

#### SQLite Tables

```sql
CREATE TABLE material_pricing (
    sku_id      TEXT PRIMARY KEY,
    description TEXT,
    unit_price  REAL,      -- INR per meter
    currency    TEXT       -- 'INR'
);

CREATE TABLE service_pricing (
    service_id  TEXT PRIMARY KEY,
    description TEXT,
    cost        REAL       -- Flat INR cost
);
```

- `material_pricing`: **52 hardcoded SKUs** spanning Standard/Havells FR PVC & multicore (`₹12–₹890/m`), Riyadh single/multicore/THHN (`₹25–₹900/m`), generic fallback (`GENERIC_4SQMM`, `₹65/m`), 11kV/33kV/66kV/132kV XLPE & EHV cables (`₹850–₹42,000/m`), LT Armoured (`₹220–₹1,200/m`), and 5 imperfect-match SDSC SHAR targets (`CTRL_25C_1.5_PVC`, `INST_12P_0.5_ARM`, `INST_18P_0.5_ARM`, `LAN_CAT6_ARM_STD`, `EQ_PTFE_19_STR`).
- `service_pricing`: **11 entries** covering Testing (`TEST_HV_SPARK`, `TEST_RESISTANCE`, `TEST_FLAMMABILITY`, `TEST_INSULATION`, `TEST_AGING`), Packaging (`PKG_DRUM_WOOD`, `PKG_DRUM_STEEL`), Logistics (`LOGISTICS_LOCAL`, `LOGISTICS_NATIONAL`), and Certification (`CERT_TPI`, `CERT_BIS`), ranging from `₹500` to `₹15,000`.

#### `data/` Directory & Root Artifact Inventory

| Path | Role | Contents / Notes |
|---|---|---|
| `data/mock_rfp.json` | Demo simulation fixture | DMRC tender (`RFP_ID_041289`): 4.0 sq.mm FR PVC (15,000 m), 16 sq.mm 4-core PVC (5,000 m), and 3 factory tests. |
| `data/pdfs/` | Source catalogue & sample NIT PDFs | `Standard_Catalogue_Cables.pdf`, `Wires-Wiring-Catalogue.pdf` (indexed by `ingest.py`), plus `BSES_33KV_Power_Cable_NIT.pdf`, `RITES_66KV_XLPE_Cable_NIT.pdf` (not in `CATALOGUE_FILES`). |
| `data/downloads/` | Downloaded / uploaded NIT PDFs | UUID-named PDFs saved by `/api/upload-rfp`, `DiscoveryAgent`, and `BasePortalScraper` (and original filename from `BHELScraper`). |
| `data/vectordb/` | Legacy ChromaDB | Legacy vector store (`VECTORDB_PATH`), ignored by git. |
| `data/vectordb_catalogue/` | Active Catalogue ChromaDB | Persisted BGE-M3 cosine collection built by `ingest.py`. |
| `data/vectordb_tenders/` | Active Tenders ChromaDB | Persisted BGE-M3 cosine collection populated incrementally by `src/ingest_service.py`. |
| `temp_rfp.pdf`, `specifications_of_copper_cables_2024-01-22-15-20-17_380f50986d0879644a51cbad3392c672.pdf` | Root PDF artifacts | `temp_rfp.pdf` written by legacy `app.py`; `specifications_of_copper_cables_2024-01-22-15-20-17_380f50986d0879644a51cbad3392c672.pdf` is a standalone copper cable specification PDF in the repo root, unreferenced by code. |
| `.dist/` | Root directory | Empty directory at repository root. |
| `frontend/dist/` | Prebuilt SPA output | Compiled Vite production assets (`index.html`, `assets/`). |

---

## 7. Contributor Notes & Known Codebase Nuances

The following behaviors are verified directly in the current source files and are important for contributors modifying or debugging the codebase:

1. **`PricingAgent.calculate_quote()` Loop Indentation Bug (`src/pricing_agent.py`, lines 178–190):**
   The `if price > 0:` block that calculates `subtotal = price * qty`, adds to `total_material_cost`, and appends to `line_items` is indented at the outer function scope rather than inside `for i, item in enumerate(matched_items, 1):`. As a result, for multi-item RFPs, only the **last** item processed in the loop is included in `line_items` and `total_material_cost`.
2. **`retry.py` Exception Filtering Mismatch (`src/utils/retry.py`, lines 13–24):**
   `_RETRYABLE` defaults to `(Exception,)`, then immediately tries `import google.api_core.exceptions as _gexc` and narrows `_RETRYABLE` to Google API exceptions (`ResourceExhausted`, `ServiceUnavailable`, `DeadlineExceeded`, `InternalServerError`). Because `langchain-google-genai>=2.0.0` is in `requirements.txt`, when `google-api-core` is installed, Groq/HTTP exceptions raised by `ChatGroq` are **not** subclasses of `_RETRYABLE` and will not be retried by `invoke_with_retry`.
3. **Manifest & Env Template Drift (`requirements.txt`, `env.example`):**
   Active agents import `langchain_groq` (`ChatGroq`), `langchain_chroma` (`Chroma`), `playwright`, `firecrawl` (`test_firecrawl.py`), and `streamlit` (`app.py`), none of which are listed in `requirements.txt`. Likewise, `env.example` lists `GOOGLE_API_KEY` and `TAVILY_API_KEY`, whereas all active LLM agents strictly require `GROQ_API_KEY`.
4. **DuckDuckGo vs. Tavily & Unused `portals` Parameter (`src/discovery_agent.py`):**
   Despite importing `TAVILY_MAX_RESULTS` and referencing Tavily in the class docstring, `DiscoveryAgent._search_tenders(self, portals)` queries `ddgs.DDGS().text(..., max_results=6)` and does not use the `portals` parameter inside `_search_tenders`.
5. **Frontend `cancelJob` HTTP Method Mismatch (`frontend/src/api/client.ts`, lines 53–54):**
   `api.cancelJob(jobId)` calls `post('/jobs/' + jobId, null)` (`POST`) instead of `DELETE /api/jobs/{job_id}` defined in `backend/routers/jobs.py` (no UI component currently invokes `cancelJob`).
6. **Duplicate & Omitted Schema Fields (`backend/models.py`, `frontend/src/api/types.ts`):**
   - `TenderCandidate` in `backend/models.py` defines `is_best: bool = False` twice (lines 79 and 81).
   - `LineItem` in both `backend/models.py` and `frontend/src/api/types.ts` omits `is_rate_contract`, though `PricingAgent` emits it and `ProposalPanel.tsx` reads `(item as any).is_rate_contract` (it passes through FastAPI because `JobStatusResponse.final_quote` and `ProposalResult.final_quote` are typed as `dict`).
   - `SkuMatch.quantity` is typed as `int` in `backend/models.py` and `number` in `types.ts`, whereas `TechnicalAgent`'s prompt instructs the LLM to output `null` when quantity is unstated (`PipelinePanel.tsx` guards this with `sku.quantity != null`).
7. **HITL Re-Execution Without Checkpointer (`src/master_agent.py`, `backend/job_manager.py`):**
   `workflow.compile()` has no LangGraph checkpointer. Instead, `job_manager._run_graph_sync()` exits early after the `technical` node when `needs_human_review` is `True`, and `_run_resume_sync()` re-invokes `agent_workflow.stream()` from the beginning with `skip_discovery=True`, `skip_decomposition=True`, and cached `_technical_reqs`/`_testing_reqs`/`_commercial_reqs`, ignoring earlier node outputs. Note also that `_run_resume_sync()` does not perform a second interrupt check after `technical`, so a resumed run always proceeds through `pricing` and `synthesis`.
8. **SSL Verification & Filename Consistency Across Downloaders:**
   `DiscoveryAgent._download_pdf()` passes `verify=False` (with `urllib3.disable_warnings`) and triggers `ingest_pdf_to_tenders_db()`, whereas `BasePortalScraper._download_url()` does not pass `verify=False` and `_save_pdf()` does not trigger `ingest_pdf_to_tenders_db()`. Additionally, `BHELScraper.download_nit()` saves files using `download.suggested_filename` instead of a UUID filename.
9. **Unwired Auth & Unused Frontend Assets:**
   `APP_PASSWORD` / `APP_PASSWORD_ENV_KEY` (`src/config.py`) is not wired into FastAPI auth middleware. In `frontend/`, `tailwindcss` is configured in `devDependencies` (`frontend/package.json`) and `frontend/src/App.css` remains from the Vite template, but neither is imported; components use inline `React.CSSProperties` objects and `frontend/src/index.css`.
10. **Stale Documentation in Existing Files:**
    `readme.md` describes Streamlit, Gemini 1.5 Flash, and a non-existent `src/product_manager.py`. `SynthesisAgent`'s docstring (`src/synthesis_agent.py`) also mentions Gemini despite instantiating `ChatGroq`.
