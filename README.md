---
title: Cable Tender & Bid Engineering API
emoji: ⚡
colorFrom: indigo
colorTo: blue
sdk: gradio
sdk_version: 5.25.2
app_file: app.py
---

# Autonomous Cable Tender & Bid Engineering Platform (Enterprise v3.5)

An end-to-end **B2B / Government Electrical Cable RFP Automation & Bid Engineering Platform** designed for industrial cable OEMs and EPC bid desks (LT, HT, EHV 11 kV–132 kV, Control, Instrumentation, Solar PV, and Armoured Data cables).

It automates the full bid-desk lifecycle—from **live PSU portal harvesting & vendor email-alert ingestion** and **PQR Go/No-Go screening**, through **layout-aware multi-format BOQ extraction with anti-hallucination verification**, **parametric electrical hard-constraint SKU matching & adversarial GTP auditing**, to **interactive IEEMA/LME costing, Make-to-Order BOM estimation, Reverse Auction floor simulation, GePNIC Excel BOQ template filling, and 1-click Submission ZIP assembly**—governed by **JWT RBAC** and an **immutable audit trail**.

---

## Live Production Deployment

| Service | Live URL | Hosting |
|---|---|---|
| **Web Application (React + TypeScript)** | **https://ey-rfp-bid-platform.vercel.app** | Vercel (Auto-deploy from `main`) |
| **Backend API & Live Benchmark Dashboard** | **https://mvr888-rfp-bid-backend.hf.space** | Hugging Face Spaces (ZeroGPU Free) |
| **Interactive OpenAPI / Swagger Docs** | **https://mvr888-rfp-bid-backend.hf.space/docs** | FastAPI |
| **API Health Endpoint** | **https://mvr888-rfp-bid-backend.hf.space/api/health** | Live Status JSON |

### Demo RBAC Accounts
Sign in at **https://ey-rfp-bid-platform.vercel.app** with any role to test separated permissions:

| Role | Email | Password | Permissions |
|---|---|---|---|
| **Admin** | `admin@bidops.local` | `admin123` | Full platform, RBAC, Vault, Scheduler, HITL & Repricing |
| **Sales Coordinator** | `sales@bidops.local` | `sales123` | Tender Discovery, Inbox, Portal Scheduler & Email Alerts |
| **Chief Cable Engineer** | `engineer@bidops.local` | `eng123` | Engineering HITL Sign-Off, SKU Overrides, Certificate Vault & Verification |
| **Commercial Head** | `commercial@bidops.local` | `comm123` | Live LME Repricing, Reverse Auction Floor, BOQ Template Filler & Exports |

---

## Architecture Overview

```mermaid
flowchart LR
    subgraph Discovery["1. Tender Acquisition"]
        P["Govt Portals (RITES, IREPS, NTPC, BHEL, GeM, CPPP)"]
        E["Vendor Email Alerts (IMAP / Webhook)"]
        U["Packet Upload (.PDF, .XLSX, .DOCX, .ZIP)"]
    end

    subgraph Verify["2. Verification & PQR Gate"]
        B["Layout Parser + BOQ Integrity Certificate\n(Sequence Gaps, Checksum, Verbatim Grounding)"]
        PQR["PQR Go/No-Go Engine +\nBIS/CPRI/ERDA Certificate Vault"]
    end

    subgraph Agents["3. Multi-Agent LangGraph Pipeline"]
        T["Parametric PIM (88 SKUs) + Hybrid RAG\n+ Semantic GTP Trap Detector + Adversarial Critic"]
        H["Engineer HITL Review\n(Pause if <75% or UNVERIFIED_IN_DATASHEET)"]
        C["Commercial Pricing Engine\n(LME Cu/Al, Drums, Freight, Finance, 18% GST)"]
        S["Bid Synthesis + Bid-Desk Tools\n(Pre-Bid Queries, MTO BOM, RA Floor, BOQ Filler)"]
    end

    subgraph Output["4. Portal-Ready Deliverables"]
        Z["Submission ZIP (.xlsx BOQ + .docx Offer +\nPQR PDF + Vault Certs + Pre-Bid Queries)"]
    end

    P & E & U --> B --> PQR --> T
    T -->|< 75% / Flagged| H --> C
    T -->|>= 75% Verified| C
    C --> S --> Z
```

---

## Key Capabilities (Enterprise v3.5)

### 1. Tender Discovery, Lifecycle Verification & Email-Alert Ingestion
- **Standing Background Portal Scheduler** (`src/scheduler.py`): Periodically harvests RITES, IREPS, NTPC, BHEL, GeM, and CPPP with run telemetry, corrigendum/deadline-extension detection, and rolling 7-run yield anomaly alerts (`DEGRADED_YIELD_ALERT`).
- **Active-Only Exclusivity & Rejected-Listings Audit** (`src/db.py`, `backend/routers/verification.py`): Automatically archives past-deadline bids (`EXPIRED_ARCHIVED`) and logs every excluded non-cable portal listing (`rejected_tenders`) so coordinators can audit false negatives.
- **Official Vendor Email-Alert Ingestion** (`src/email_ingest.py`): Parses GeM, CPPP, NIC, and PSU alert emails & corrigenda via `IMAP4_SSL`, webhook (`POST /api/tenders/email-ingest`), or UI paste-tester.

### 2. Layout-Aware Multi-Format Document Parsing & BOQ Completeness Proofs
- **Multi-Format Parser** (`src/document_parser.py`): Two-stage high-speed PDF parsing (`pypdf` section index → targeted `pdfplumber` table-grid extraction), native GePNIC `.xlsx` BOQ extraction, `.docx`, and multi-file `.zip` unpacking with automatic Corrigendum override priority.
- **BOQ Completeness & Anti-Hallucination Certificate** (`src/verification_engine.py`):
  - **Sequence Continuity:** Flags missing intermediate serial numbers (e.g., `1, 2, 4` → `GAP_DETECTED: missing [3]`).
  - **Grand-Total Checksum:** Verifies `sum(boq_items.quantity)` against stated `Total` / `Grand Total` rows.
  - **Verbatim Source-Span Grounding:** Scores token & quantity attestation per item (`DUAL_PASS_VERIFIED` / `VERBATIM`).
  - **Excluded Non-Cable Rows Inspector:** Surfaces every filtered non-cable table row (transformers, switchgear, annexure headers) in a collapsible UI drawer.

### 3. Parametric Engineering Matching, Semantic GTP Trap Detection & Golden Benchmark
- **88-SKU Parametric Cable PIM + Hybrid RAG** (`src/spec_engine.py`, `src/technical_agent.py`): Enforces strict electrical hard constraints (no undersized conductors, no down-rated voltage, no copper-to-aluminium substitution, no magnetic steel armour on single-core AC feeders) fused with BM25 + dense ChromaDB retrieval (`rfp_id`-isolated).
- **Hidden Semantic GTP Trap Detector (`UNVERIFIED_IN_DATASHEET`)**: Audits 10 high-risk utility clauses (`TR-XLPE`, longitudinal water-blocking, embedded OFC, `IEC 60331` fire survival, anti-termite/anti-rodent, unearthed `33/33 kV (UE)`, corrugated Al sheath, `LSZH`, `EN 50618` solar, individual/overall pair screen). Unattested clauses cap confidence at `<= 68%` to force Engineering HITL review.
- **Independent Adversarial GTP Critic**: Dedicated secondary LLM review on HT/EHV (`>= 11 kV`) and flagged items.
- **14-Case Golden Benchmark Suite** (`src/golden_benchmark.py`, UI Tab 5): Verifies **100% Syntactic Top-1 Precision**, **0.0% Unsafe Substitution Escape Rate**, **100% Semantic GTP Trap Catch Rate**, and **100% BOQ/Lifecycle Catch Rate**, plus a live Production HITL Override Feedback Loop.

### 4. PQR Go/No-Go Engine & Compliance Certificate Vault
- **Automated PQR Eligibility** (`src/pqr_agent.py`): Evaluates max voltage capability, annual turnover, past supply track record, and valid BIS/CPRI/ERDA/ISO/RDSO certificates before committing engineering effort.
- **Certificate Vault & Expiry Alerts** (`backend/routers/company.py`): Tracks active/expiring statutory certificates and auto-bundles matched PDFs into every **Submission ZIP**.

### 5. Interactive Commercial Workbench & Bid-Desk Suite (v3.5)
- **Live LME / IEEMA Costing Workbench** (`src/pricing_agent.py`): Per-line Margin %, Discount %, and Quantity overrides; live Copper/Aluminium metal indices; drum calculation; FOR freight & transit insurance; working-capital credit-days, EMD & PBG finance costs; and 18% GST (`HSN 8544`).
- **Pre-Bid Query Generator** (`src/bidding_tools.py`): Auto-drafts prioritized utility clarification queries from `UNVERIFIED_IN_DATASHEET` clauses, technical deviations, BOQ gaps, and PQR checks—exportable as `.xlsx` and auto-bundled into the Submission ZIP.
- **Make-to-Order (MTO) Parametric Cable BOM Coster**: Computes IS 8130 / IS 7098 conductor, insulation, screen, armour, and sheath weights (`kg/km`), drum count, and ex-works/landed valuation for custom non-catalog cables.
- **Reverse Auction (RA) Floor-Price & Live L1 Simulator**: Calculates hard break-even cost, board walk-away floor, RA headroom, live L1 traffic-light verdict (`SAFE_TO_BID` / `THIN_MARGIN_WARN` / `WALK_AWAY_LOSS`), and round-by-round bid ladder.
- **GePNIC / Utility Excel BOQ Template Filler**: Upload any official `.xlsx` / `.xlsm` tender BOQ template; auto-fills matched Basic Unit Rate & GST % cells while strictly preserving all Excel formulas (`=C2*E2`, `=SUM(...)`) and merged headers.

---

## Local Development & Deployment

### Option A — Local Zero-Docker Quickstart (Windows PowerShell)
1. Create `.env` in the repo root:
   ```env
   GROQ_API_KEY=gsk_your_key_here
   JWT_SECRET_KEY=replace-with-a-random-secret
   ```
2. Launch backend (`http://127.0.0.1:9571`) and React frontend (`http://localhost:9572`) in one command:
   ```powershell
   .\start_platform.ps1
   ```

### Option B — Multi-Worker Production Docker Stack (PostgreSQL 16 + pgvector + Redis + Nginx)
```powershell
docker compose up --build
```
Open **http://localhost:8080**.

### Option C — \$0 Cloud Deployment (Vercel + Hugging Face Spaces)
- **Backend:** Push the zero-binary `hf-deploy` branch to a free Hugging Face Gradio ZeroGPU Space ([app.py](app.py) serves Gradio at `/` and mounts all FastAPI `/api/*` routes on port `7860`). Add `GROQ_API_KEY` and `JWT_SECRET_KEY` (plus optional Supabase/Neon `DATABASE_URL`) under Space Secrets.
- **Frontend:** Import this repo in Vercel with **Root Directory** = `frontend` and `VITE_API_BASE_URL=https://<your-space>.hf.space`.

---

## Automated Verification & Test Suites

```powershell
# 1. Golden 14-case benchmark, BOQ integrity, semantic GTP traps & lifecycle verification
.\.venv\Scripts\python.exe tests\test_verification.py

# 2. v3.5 Bid-Desk Tools (Pre-Bid Queries, MTO BOM Coster, RA Floor, GePNIC BOQ Filler)
.\.venv\Scripts\python.exe tests\test_bidding_tools.py

# 3. Enterprise governance (JWT/RBAC, Scheduler, Email Alerts, PQR Vault, Repricing, Submission ZIP)
.\.venv\Scripts\python.exe tests\test_enterprise.py

# 4. Core catalog, 248-page PDF layout parser, spec engine & XLSX/DOCX exporters
.\.venv\Scripts\python.exe tests\test_platform.py

# 5. Frontend lint & strict TypeScript production build
cd frontend; npm run lint; npm run build
```

---

## Repository Structure

```text
├── app.py                        # Hugging Face Spaces entrypoint (Gradio + mounted FastAPI)
├── setup_sql.py                  # 88-SKU Parametric PIM, RBAC users, Vault & schema init
├── ingest.py                     # Table-preserving ChromaDB catalogue vector builder
├── backend/
│   ├── main.py                   # FastAPI app, lifespan scheduler, CORS & routers
│   ├── job_manager.py            # Async LangGraph runner, HITL pause/resume & persistence
│   ├── worker.py                 # Standalone Redis queue worker for horizontal scale
│   └── routers/                  # auth, company, scheduler, verification, bidding_tools, jobs
├── src/
│   ├── document_parser.py        # Layout-aware PDF, XLSX, DOCX, ZIP + Corrigendum parser
│   ├── verification_engine.py    # BOQ integrity verifier, semantic GTP traps & adversarial critic
│   ├── golden_benchmark.py       # 14-case engineering & completeness regression benchmark
│   ├── spec_engine.py            # Electrical hard-constraint parser & compliance scorer
│   ├── technical_agent.py        # Hybrid RAG + parametric matcher + critic orchestrator
│   ├── pricing_agent.py          # Deterministic LME/IEEMA, drums, freight, finance & GST engine
│   ├── bidding_tools.py          # Pre-Bid Queries, MTO BOM Coster, RA Simulator & BOQ Filler
│   ├── pqr_agent.py              # PQR Go/No-Go evaluator & certificate matcher
│   ├── export_service.py         # Excel BOQ/GTP, Word Proposal, PQR PDF & Submission ZIP
│   ├── scheduler.py              # Background portal harvester & yield anomaly detector
│   ├── email_ingest.py           # IMAP & webhook parser for GeM/CPPP/NIC alert emails
│   ├── portals/                  # Pluggable RITES, IREPS, NTPC, BHEL, GeM, CPPP scrapers
│   └── pg_schema.sql             # PostgreSQL + pgvector production DDL
├── frontend/                     # React 19 + TypeScript + Vite + Zustand 5-tab Workbench
├── tests/                        # test_verification, test_bidding_tools, test_enterprise, test_platform
└── docker-compose.yml            # Postgres + pgvector, Redis, API, Worker & Nginx stack
```
