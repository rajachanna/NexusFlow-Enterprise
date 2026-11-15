FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 NF_HOST=0.0.0.0 NF_PORT=8080 NF_DB_PATH=/data/nexusflow.sqlite3
WORKDIR /app
COPY pyproject.toml README.md ./
COPY nexusflow ./nexusflow
RUN pip install --no-cache-dir . && useradd --uid 10001 --create-home nexus && mkdir -p /data && chown -R nexus:nexus /data
USER nexus
EXPOSE 8080
CMD ["nexusflow", "serve"]
