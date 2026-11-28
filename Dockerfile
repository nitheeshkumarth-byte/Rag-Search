FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    SEARCH_BIND_HOST=0.0.0.0 \
    SEARCH_PORT=8775 \
    SEARCH_DATA_DIR=/data

WORKDIR /app
COPY api.py pyproject.toml requirements.txt README.md ./
COPY rag/ ./rag/
RUN pip install --no-cache-dir . \
    && mkdir -p /data \
    && chown 10001:10001 /data

USER 10001:10001
EXPOSE 8775
VOLUME ["/data"]
ENTRYPOINT ["workplace-search"]
