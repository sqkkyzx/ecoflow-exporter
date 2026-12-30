FROM python:3.12-slim-bookworm

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    EXPORTER_LISTEN=0.0.0.0 \
    EXPORTER_PORT=9098

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates openssl \
    && rm -rf /var/lib/apt/lists/*
RUN groupadd --gid 10001 exporter \
    && useradd --uid 10001 --gid exporter --no-create-home --shell /usr/sbin/nologin exporter

WORKDIR /app
COPY requirements.txt ./requirements.txt
RUN python -m pip install --no-cache-dir --disable-pip-version-check -r requirements.txt

COPY --chown=10001:10001 exporter.py ./
COPY --chown=10001:10001 \
    ecoflow_exporter/__init__.py \
    ecoflow_exporter/account.py \
    ecoflow_exporter/build_info.py \
    ecoflow_exporter/cloud.py \
    ecoflow_exporter/collector.py \
    ecoflow_exporter/config.py \
    ecoflow_exporter/device_models.py \
    ecoflow_exporter/measurements.py \
    ecoflow_exporter/metrics.py \
    ecoflow_exporter/mqtt_session.py \
    ecoflow_exporter/protocol.py \
    ecoflow_exporter/recovery.py \
    ecoflow_exporter/sessions.py \
    ecoflow_exporter/web.py \
    ./ecoflow_exporter/
COPY --chown=10001:10001 scripts/generate_tls.py ./scripts/
COPY --chown=10001:10001 LICENSE NOTICE ./
COPY --chown=10001:10001 vendor/ ./vendor/

ARG VCS_REF=unknown
RUN printf '%s\n' "$VCS_REF" > /app/REVISION

USER 10001:10001
EXPOSE 9098
HEALTHCHECK --interval=30s --timeout=3s --start-period=15s --retries=3 \
    CMD ["python", "exporter.py", "--healthcheck"]
ENTRYPOINT ["python", "-u", "exporter.py"]
