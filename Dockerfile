# Una imagen para la API y la UI (C14): cambia solo el comando de inicio.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY app/ app/
COPY data/ data/
COPY skills/ skills/
COPY evals/ evals/
COPY scripts/ scripts/
COPY tests/ tests/
COPY ui/ ui/

# Estado durable (SQLite, checkpoints, índice Qdrant local, trazas) en /app/var, montado desde ./var.
ENV DB_PATH=/app/var/mesa_ayuda.db \
    CHECKPOINTS_PATH=/app/var/checkpoints.db \
    QDRANT_PATH=/app/var/qdrant \
    TRACES_DIR=/app/var/traces
RUN useradd --create-home --uid 1000 app && mkdir -p /app/var && chown -R app /app/var
COPY docker/entrypoint.sh /usr/local/bin/entrypoint.sh
ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]

EXPOSE 8000 8501
CMD ["uvicorn", "app.api:app", "--host", "0.0.0.0", "--port", "8000"]
