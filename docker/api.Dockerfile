# Image de l'API FastAPI (T11, T13). Aucun secret : DB_URL est fourni au lancement
# (docker-compose.yml, lu dans .env), jamais copié dans l'image (voir .dockerignore).
FROM python:3.12-slim

# libgomp1 : OpenMP, nécessaire à LightGBM (M1, M2, M3).
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONIOENCODING=utf-8
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Code, modèles et fichiers versionnés lus à l'exécution (queries.jsonl, m3_metrics.json).
COPY src/ src/
COPY scripts/ scripts/
COPY models/ models/
COPY results/ results/
COPY data/workload/ data/workload/

RUN useradd --create-home --uid 1000 app
USER app

EXPOSE 8000
CMD ["uvicorn", "src.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
