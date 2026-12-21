FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV PYTHONPATH=/app
ENV FASTEMBED_CACHE_PATH=/opt/fastembed_cache
ENV MALLOC_ARENA_MAX=2
ENV OMP_NUM_THREADS=1

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends gcc libpq-dev \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt

# Bake the ONNX models into the image so containers start fast and stay offline
RUN python -c "import os; from fastembed import TextEmbedding; from fastembed.rerank.cross_encoder import TextCrossEncoder; d=os.environ['FASTEMBED_CACHE_PATH']; TextEmbedding('sentence-transformers/all-MiniLM-L6-v2', cache_dir=d, threads=1); TextCrossEncoder('Xenova/ms-marco-MiniLM-L-6-v2', cache_dir=d, threads=1)"
ENV HF_HUB_OFFLINE=1

COPY . /app/

EXPOSE 8000

CMD ["sh", "-c", "uvicorn main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips '*'"]
