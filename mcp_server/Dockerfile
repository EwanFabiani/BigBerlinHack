FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    MCP_TRANSPORT=streamable-http \
    MCP_HOST=0.0.0.0 \
    MCP_PORT=8001

WORKDIR /app

RUN groupadd --system mcpuser && \
    useradd --system --gid mcpuser --home-dir /app --shell /usr/sbin/nologin mcpuser

COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -r requirements.txt

COPY . .
RUN chown -R mcpuser:mcpuser /app

USER mcpuser

EXPOSE 8001

CMD ["python", "server.py"]
