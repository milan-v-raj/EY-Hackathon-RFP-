# ingest.py — Rebuild Product Catalogue Vector DB using Layout & Table-Aware PDF Parser
import shutil
import sys
from pathlib import Path

from langchain_chroma import Chroma
from langchain_core.documents import Document
from langchain_huggingface import HuggingFaceEmbeddings
from langchain_text_splitters import RecursiveCharacterTextSplitter

from src.config import (
    CATALOGUE_DB_PATH,
    CATALOGUE_FILES,
    CHUNK_OVERLAP,
    CHUNK_SIZE,
    EMBEDDING_DEVICE,
    EMBEDDING_MODEL,
    PDFS_PATH,
)
from src.document_parser import TenderDocumentParser

print("=" * 64)
print("RFP Platform — Layout-Aware Catalogue Vector DB Rebuild")
print(f"  Embedding model : {EMBEDDING_MODEL}")
print(f"  Chunk size      : {CHUNK_SIZE} chars / {CHUNK_OVERLAP} overlap")
print(f"  Output path     : {CATALOGUE_DB_PATH}")
print("=" * 64)

if Path(CATALOGUE_DB_PATH).exists():
    shutil.rmtree(CATALOGUE_DB_PATH)

parser = TenderDocumentParser()
documents: list[Document] = []

for filename in CATALOGUE_FILES:
    filepath = Path(PDFS_PATH) / filename
    if not filepath.exists():
        print(f"  WARNING: {filename} not found — skipping")
        continue
    print(f"\nParsing catalogue with table grid extraction: {filename}")
    parsed = parser.parse(str(filepath))
    for section in ("header_text", "boq_text", "tech_text"):
        txt = parsed.get(section, "")
        if txt and txt.strip():
            documents.append(
                Document(
                    page_content=txt,
                    metadata={"source": filename, "section": section},
                )
            )

if not documents:
    print("  No catalogue PDFs found in data/pdfs/ — indexing 88 parametric SKUs from SQL master...")
    from src.db import list_all_skus
    for sku in list_all_skus():
        text = (
            f"SKU: {sku['sku_id']} | Family: {sku.get('product_family', '')} | "
            f"Description: {sku['description']} | Voltage: {sku.get('voltage_kv', '')} kV | "
            f"Cores: {sku.get('cores', '')} | Area: {sku.get('cross_section_sqmm', '')} sq.mm | "
            f"Conductor: {sku.get('conductor_material', '')} | Insulation: {sku.get('insulation', '')} | "
            f"Armour: {sku.get('armour_type', '')} | Standard: {sku.get('standard_code', '')} | "
            f"Base Rate: INR {sku.get('unit_price', 0)}/m"
        )
        documents.append(Document(page_content=text, metadata={"source": "parametric_pim_master", "sku_id": sku["sku_id"]}))

if not documents:
    print("ERROR: No catalogue documents or SKUs available to index.")
    sys.exit(1)

splitter = RecursiveCharacterTextSplitter(
    chunk_size=CHUNK_SIZE,
    chunk_overlap=CHUNK_OVERLAP,
    separators=["\n\n", "\n", " ", ""],
)
chunks = splitter.split_documents(documents)
print(f"Split into {len(chunks)} table-preserving chunks")

embedding_fn = HuggingFaceEmbeddings(
    model_name=EMBEDDING_MODEL,
    model_kwargs={"device": EMBEDDING_DEVICE},
    encode_kwargs={"normalize_embeddings": True},
)

db = Chroma.from_documents(
    documents=chunks,
    embedding=embedding_fn,
    persist_directory=CATALOGUE_DB_PATH,
    collection_metadata={"hnsw:space": "cosine"},
)
print(f"Vector DB built successfully ({db._collection.count()} chunks indexed).")
