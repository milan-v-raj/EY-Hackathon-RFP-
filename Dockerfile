# Dockerfile — Production Hugging Face Spaces Docker Image (Free 16 GB RAM, Port 7860)
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HF_HUB_DISABLE_XET=1 \
    TRANSFORMERS_NO_TORCHVISION=1 \
    HF_HOME=/app/.cache/huggingface \
    PORT=7860

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential libpq-dev curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Install lightweight CPU-only PyTorch first (~200 MB vs ~2.5 GB CUDA wheel)
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu \
    && pip install --no-cache-dir -r /app/requirements.txt

COPY setup_sql.py ingest.py /app/
COPY src /app/src
COPY backend /app/backend
COPY data/mock_rfp.json /app/data/mock_rfp.json

RUN mkdir -p /app/data/pdfs /app/data/downloads /app/data/exports /app/data/certificates \
             /app/data/vectordb_catalogue /app/data/vectordb_tenders /app/.cache/huggingface \
    && (curl -fsSL "https://raw.githubusercontent.com/milan-v-raj/EY-Hackathon-RFP-/main/data/pdfs/Standard_Catalogue_Cables.pdf" -o /app/data/pdfs/Standard_Catalogue_Cables.pdf || true) \
    && (curl -fsSL "https://raw.githubusercontent.com/milan-v-raj/EY-Hackathon-RFP-/main/data/pdfs/Wires-Wiring-Catalogue.pdf" -o /app/data/pdfs/Wires-Wiring-Catalogue.pdf || true) \
    && python setup_sql.py \
    && python ingest.py \
    && chmod -R 777 /app/data /app/.cache /app/pricing_data.db

EXPOSE 7860

CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "7860"]
