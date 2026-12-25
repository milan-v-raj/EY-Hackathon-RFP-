# src/ingest_service.py — Tenant/Tender-Isolated Vector Ingestion Service
import logging
import shutil
from pathlib import Path
from threading import Thread
from typing import Any

from langchain_core.documents import Document

logger = logging.getLogger(__name__)

_ingested: set[str] = set()


def ingest_pdf_to_tenders_db(
    pdf_path: str,
    rfp_id: str | None = None,
    blocking: bool = False,
    parsed_data: dict[str, Any] | None = None,
) -> None:
    """
    Ingest a tender document into vectordb_tenders with explicit `rfp_id` isolation.
    Accepts pre-parsed `parsed_data` so large 100+ page PDFs are never parsed twice!
    """
    key = f"{pdf_path}::{rfp_id or ''}"
    if key in _ingested:
        return

    def _run():
        try:
            _ingest_sync(pdf_path, rfp_id=rfp_id, parsed_data=parsed_data)
            _ingested.add(key)
        except Exception as e:
            logger.warning("Tender vector ingest failed for %s: %s", pdf_path, e)

    if blocking:
        _run()
    else:
        t = Thread(target=_run, daemon=True)
        t.start()


def _ingest_sync(
    file_path: str,
    rfp_id: str | None = None,
    parsed_data: dict[str, Any] | None = None,
) -> None:
    from langchain_chroma import Chroma
    from langchain_text_splitters import RecursiveCharacterTextSplitter
    from src.config import CHUNK_OVERLAP, CHUNK_SIZE, TENDERS_DB_PATH
    from src.document_parser import TenderDocumentParser
    from src.technical_agent import _get_shared_embeddings

    p = Path(file_path)
    if not p.exists() and not parsed_data:
        return

    parsed = parsed_data or TenderDocumentParser().parse(str(p))
    if "error" in parsed:
        return

    blocks = [
        ("header", parsed.get("header_text", "")),
        ("boq", parsed.get("boq_text", "")),
        ("tech_spec", parsed.get("tech_text", "")),
        ("testing_commercial", parsed.get("comm_text", "")),
    ]
    raw_docs = [
        Document(
            page_content=text,
            metadata={
                "source": str(p.resolve()) if p.exists() else file_path,
                "filename": p.name,
                "section": sec,
                "rfp_id": rfp_id or p.stem,
            },
        )
        for sec, text in blocks
        if text and text.strip()
    ]
    if not raw_docs:
        return

    splitter = RecursiveCharacterTextSplitter(
        chunk_size=CHUNK_SIZE, chunk_overlap=CHUNK_OVERLAP
    )
    chunks = splitter.split_documents(raw_docs)
    if not chunks:
        return

    emb = _get_shared_embeddings()
    if emb is None:
        return

    db = Chroma(
        persist_directory=TENDERS_DB_PATH,
        embedding_function=emb,
        collection_metadata={"hnsw:space": "cosine"},
    )

    tag_id = rfp_id or p.stem
    existing = db._collection.get(where={"rfp_id": tag_id}, limit=1)
    if existing and existing.get("ids"):
        return

    db.add_documents(chunks)
    logger.info("Ingested %d isolated chunks for tender '%s'", len(chunks), tag_id)


def rebuild_tenders_db() -> None:
    from src.config import DOWNLOADS_PATH, TENDERS_DB_PATH
    if Path(TENDERS_DB_PATH).exists():
        shutil.rmtree(TENDERS_DB_PATH)
    for pdf_path in Path(DOWNLOADS_PATH).glob("*.pdf"):
        ingest_pdf_to_tenders_db(str(pdf_path), rfp_id=pdf_path.stem, blocking=True)
