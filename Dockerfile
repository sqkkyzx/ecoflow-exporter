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

COPY --chown=10001:10001 exporter.py protocol.py device_models.py recovery.py metrics.py ./
COPY --chown=10001:10001 build_info.py config.py cloud.py collector.py sessions.py web.py ./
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
