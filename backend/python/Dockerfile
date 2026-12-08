# PERSEPHONE Scientific Compute Runtime. Build from the repository root:
#   docker build -f backend/python/Dockerfile .
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app
WORKDIR /app

COPY backend/python/requirements.lock backend/python/requirements.lock
RUN pip install --no-cache-dir torch==2.14.1 --index-url https://download.pytorch.org/whl/cpu \
 && pip install --no-cache-dir -r backend/python/requirements.lock

COPY backend/python backend/python
COPY datasets datasets
COPY schemas schemas
COPY research research

RUN useradd --create-home --uid 10001 persephone && mkdir -p /run/persephone datasets/evidence_cache backend/python/experiments/runs backend/python/checkpoints backend/python/logs backend/python/security_store \
 && chown -R persephone /run/persephone datasets/evidence_cache backend/python/experiments backend/python/checkpoints backend/python/logs backend/python/security_store
USER persephone

EXPOSE 5000
CMD ["python", "backend/python/app.py"]
