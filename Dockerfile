# Standalone Path of Assistant (PoE 2 Oracle) MCP Server container
# Used by Glama.ai automated MCP inspection and standalone Docker MCP runs.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY backend/requirements.txt /app/backend/requirements.txt
RUN pip install --no-cache-dir -r /app/backend/requirements.txt

COPY backend/app /app/backend/app
COPY backend/data /app/backend/data
COPY backend/mcp_server.py /app/backend/mcp_server.py

WORKDIR /app/backend

ENTRYPOINT ["python", "/app/backend/mcp_server.py"]
