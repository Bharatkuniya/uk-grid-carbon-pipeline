# Small, non-root image for the pipeline.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY src/ src/
COPY sql/ sql/

RUN useradd --create-home --uid 1001 pipeline \
    && mkdir -p /app/data/raw /app/reports \
    && chown -R pipeline /app
USER pipeline

# Default: load yesterday. Override with e.g. `--days 7` or `--start 2026-12-01`.
ENTRYPOINT ["python", "-m", "gridcarbon.pipeline"]
