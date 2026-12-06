# syntax=docker/dockerfile:1

FROM python:3.13.5-slim-bookworm@sha256:4c2cf9917bd1cbacc5e9b07320025bdb7cdf2df7b0ceaccb55e9dd7e30987419 AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /build
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

COPY services/api/requirements.lock /build/requirements.lock
RUN pip install --no-cache-dir -r /build/requirements.lock

FROM python:3.13.5-slim-bookworm@sha256:4c2cf9917bd1cbacc5e9b07320025bdb7cdf2df7b0ceaccb55e9dd7e30987419 AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH"

RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 nexus \
    && useradd --uid 10001 --gid 10001 --shell /usr/sbin/nologin --create-home nexus

WORKDIR /app
COPY --from=builder /opt/venv /opt/venv
COPY --chown=nexus:nexus services/distributed /app/services/distributed

USER nexus
STOPSIGNAL SIGTERM

CMD ["uvicorn", "services.distributed.gateway:app", "--host", "0.0.0.0", "--port", "8101"]
