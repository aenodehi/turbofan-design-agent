FROM python:3.13-slim
RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY src src
ENV PYTHONUNBUFFERED=1 MCP_HOST=0.0.0.0
EXPOSE 9003
CMD ["python", "-m", "src.server", "--transport", "streamable-http", "--port", "9003"]
