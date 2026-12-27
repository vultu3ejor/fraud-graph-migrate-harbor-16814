# Stage 1: Build offline wheelhouse from pinned requirements.lock
FROM python:3.12-slim AS wheelbuilder

ENV PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /build
COPY requirements.lock /build/requirements.lock

RUN mkdir -p /vendor/wheels && \
    pip wheel --no-cache-dir --wheel-dir=/vendor/wheels -r /build/requirements.lock

# Stage 2: Offline runtime image (installs strictly from /vendor/wheels with --no-index)
FROM python:3.12-slim AS runtime

ENV PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/workspace/environment \
    FRAUD_CLOCK_ISO=2026-05-01T00:00:00+00:00

RUN apt-get update && \
    apt-get install -y --no-install-recommends patch && \
    rm -rf /var/lib/apt/lists/*

COPY --from=wheelbuilder /vendor/wheels /vendor/wheels
COPY requirements.lock /tmp/requirements.lock

RUN pip install --no-cache-dir --no-index --find-links=/vendor/wheels -r /tmp/requirements.lock && \
    rm -f /tmp/requirements.lock

WORKDIR /workspace
COPY pyproject.toml /workspace/pyproject.toml
COPY instruction.md /workspace/instruction.md
COPY environment /workspace/environment

CMD ["uvicorn", "app.risk_api:app", "--host", "0.0.0.0", "--port", "8000"]
