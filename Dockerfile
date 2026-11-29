FROM python:3.13-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 IFIND_MCP_ENABLED=0 THESISLENS_PUBLIC=1
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY src ./src
COPY web ./web
RUN groupadd --gid 10001 thesislens \
    && useradd --system --uid 10001 --gid thesislens --no-create-home thesislens \
    && mkdir -p /app/artifacts && chown 10001:10001 /app/artifacts
USER 10001:10001
EXPOSE 8765
CMD ["sh", "-c", "exec python -m uvicorn thesislens.app:app --app-dir src --host 0.0.0.0 --port \"${PORT:-8765}\" --workers 1 --no-proxy-headers --no-access-log"]
