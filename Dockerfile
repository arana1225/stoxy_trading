# Stoxy API — production container
#
# Build:  docker build -t stoxy-api .
# Run:    docker run -p 8000:8000 -e STOXY_LOCAL_SQLITE=true stoxy-api
#
# Runs with no credentials against the bundled SQLite DB. Set DATABASE_URL (and
# drop STOXY_LOCAL_SQLITE) to point at Postgres; see .env.example for the rest.

FROM python:3.11-slim

# Build toolchain for the scientific stack (numpy/pandas/xgboost wheels that
# need compiling), plus libgomp which xgboost links against at runtime.
RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential \
        curl \
        libgomp1 \
    && rm -rf /var/lib/apt/lists/*

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Dependencies first so the layer is cached across source edits.
COPY requirements.txt ./
RUN pip install --upgrade pip && pip install -r requirements.txt

COPY . .

# Create the SQLite schema at build time so the image starts ready to serve.
# Both steps are idempotent; a mounted/external DB simply has nothing pending.
RUN python -m scripts.init_sqlite && python -m storage.migrations.runner

# Drop privileges — the app never needs root.
RUN useradd --create-home --uid 10001 stoxy \
    && chown -R stoxy:stoxy /app
USER stoxy

EXPOSE 8000

# Matches the /health endpoint's readiness contract.
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
    CMD curl -fsS http://localhost:8000/health || exit 1

CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000"]
