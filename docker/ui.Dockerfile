# Image de l'interface Streamlit (T12, T13). Elle ne parle qu'à l'API (API_URL) :
# ni DB_URL ni aucun mot de passe. La page « Modèles » lit results/ (versionné).
FROM python:3.12-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONIOENCODING=utf-8 \
    STREAMLIT_BROWSER_GATHER_USAGE_STATS=false
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY src/ src/
COPY results/ results/
# Thème de l'interface (T21 : sombre, accent cyan), lu par Streamlit dans le dossier de travail.
COPY .streamlit/ .streamlit/
# Exemples de l'écran E3 (src/ui/format.py, exemples_e3) : charge TPC-H et cas écrits du jeu de test.
COPY data/workload/queries.jsonl data/workload/queries.jsonl
COPY tests/eval/cases.yaml tests/eval/cases.yaml

RUN useradd --create-home --uid 1000 app
USER app

EXPOSE 8501
CMD ["streamlit", "run", "src/ui/app.py", "--server.address", "0.0.0.0", "--server.port", "8501", "--server.headless", "true"]
