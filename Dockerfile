FROM node:22-bookworm-slim AS web
WORKDIR /web
COPY frontend/package*.json ./
RUN npm ci --no-fund --no-audit
COPY frontend/ ./
RUN npm run build

FROM node:24-bookworm-slim AS h5
WORKDIR /mobile
COPY mobile/package*.json ./
RUN npm ci --no-fund --no-audit
COPY mobile/ ./
RUN npm run build

FROM python:3.12-slim-bookworm
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 DATA_DIR=/app/backend/data HOME=/tmp
WORKDIR /app/backend
COPY backend/requirements-linux.lock ./
RUN --mount=type=cache,target=/root/.cache/pip python -m pip install --timeout 40 --disable-pip-version-check -r requirements-linux.lock \
    && mkdir -p /app/backend/data && chown 10001:10001 /app/backend/data
COPY backend/app ./app
COPY backend/seed_docs ./seed_docs
COPY --from=web /web/dist /app/frontend/dist
COPY --from=h5 /mobile/dist/build/h5 /app/mobile/dist/build/h5
USER 10001:10001
EXPOSE 8835
HEALTHCHECK --interval=10s --timeout=4s --start-period=180s --retries=3 CMD ["python","-c","from urllib.request import urlopen; assert urlopen('http://127.0.0.1:8835/api/health', timeout=3).status == 200"]
CMD ["python","-m","uvicorn","app.main:app","--host","0.0.0.0","--port","8835","--no-access-log"]
