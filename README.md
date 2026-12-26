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

Production-grade B2B / Government Electrical Cable RFP Automation System combining a **Standing Background Portal Scheduler & Official Vendor Email-Alert Ingestion**, **Automated PQR Go/No-Go Engine & Compliance Certificate Vault**, **Layout-Aware Multi-Format Document Parsing (`.pdf`, `.xlsx`, `.docx`, `.zip`)**, **Parametric PIM Hard-Constraint & Hybrid RAG SKU Matching**, **Interactive Commercial Pricing Workbench**, **JWT RBAC Governance & Immutable Audit Trail**, and **Multi-Worker PostgreSQL (`pgvector`) + Redis + Docker Compose Deployment**.

---

## Enterprise Capabilities (v3.0)

1. **Standing Portal Scheduler & Vendor Email-Alert Ingestion** (`src/scheduler.py`, `src/email_ingest.py`, `backend/routers/scheduler.py`)
   - Async standing background harvester polling RITES, IREPS, NTPC, BHEL, CPPP, and GeM on a configurable interval with run telemetry and corrigendum/deadline-extension detection.
   - Official GeM / CPPP / NIC / IREPS vendor alert email ingestion via webhook (`POST /api/tenders/email-ingest`), IMAP4_SSL polling, or UI paste-tester.
2. **PQR Eligibility Go/No-Go Engine & Compliance Certificate Vault** (`src/pqr_agent.py`, `backend/routers/company.py`, `src/export_service.py`)
   - Evaluates tender requirements against the manufacturer's factory ceiling (`max_voltage_kv`), audited turnover, past supply track record, and active BIS/CPRI/ERDA/ISO/RDSO certificates.
   - Auto-bundles matched compliance certificates + PQR Scorecard PDF + Excel BOQ/GTP + Word Proposal into a 1-click **Complete Submission `.zip`**.
3. **Layout-Aware Multi-Format Document Parser & Parametric Engineering Matcher** (`src/document_parser.py`, `src/spec_engine.py`, `src/technical_agent.py`)
   - Two-stage high-speed PDF table extraction (`pypdf` index -> targeted `pdfplumber` geometric tables), native GePNIC `.xlsx` BOQ extraction, `.docx`, and `.zip` bundle unpacking with Corrigendum override priority.
   - 88-SKU Parametric Cable PIM enforcing electrical hard-constraint guardrails (no undersized conductors, no down-rated voltage, no magnetic steel armour on single-core AC feeders) + per-item BM25 & dense RAG with strict `rfp_id` isolation.
4. **Interactive Commercial Pricing Workbench** (`src/pricing_agent.py`, `POST /api/jobs/{id}/reprice`)
   - Editable per-line Margin %, Discount %, and Quantity overrides; live LME/IEEMA Copper & Aluminium adjustment; FOR Freight & Transit Insurance; Working Capital Credit-Days Cost; EMD & PBG Finance Cost; and 18% GST (`HSN 8544`).
5. **JWT Auth, RBAC Governance & Immutable Audit Trail** (`src/security.py`, `src/auth.py`, `backend/routers/auth.py`)
   - 4 built-in roles with separated permissions:
     - **Admin:** `admin@bidops.local` / `admin123`
     - **Sales Coordinator:** `sales@bidops.local` / `sales123`
     - **Chief Cable Engineer:** `engineer@bidops.local` / `eng123` (HITL SKU sign-off & Certificate Vault)
     - **Commercial Pricing Head:** `commercial@bidops.local` / `comm123` (Margin/LME Repricing & Bid Release)
6. **Zero-Docker Local Mode OR Multi-Worker Production Docker Stack** (`src/pg_schema.sql`, `src/event_bus.py`, `backend/worker.py`, `docker-compose.yml`)
   - Runs locally out-of-the-box on SQLite WAL + In-Memory EventBus.
   - Scales horizontally via `docker compose up --build` with **PostgreSQL 16 + `pgvector`**, **Redis Pub/Sub + Job Queue**, **Multi-Worker FastAPI API**, **Standalone Worker (`backend/worker.py`)**, and **Nginx Reverse Proxy**.

---

## Quick Start

### Option A — Local Zero-Docker Launch (Windows PowerShell)
1. Set `GROQ_API_KEY=gsk_...` in `.env`.
2. Launch both servers in one command:
   ```powershell
   .\start_platform.ps1
   ```
3. Open http://localhost:9572 and sign in with any of the 4 RBAC demo accounts.

### Option B — Production Multi-Worker Docker Stack (Postgres 16 + pgvector + Redis + Worker + Nginx)
```powershell
docker compose up --build
```
Open http://localhost:8080.

### Verification Tests
```powershell
.\.venv\Scripts\python.exe tests\test_enterprise.py
.\.venv\Scripts\python.exe tests\test_platform.py
```
