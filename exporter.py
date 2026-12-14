#!/usr/bin/env python3
"""EcoFlow exporter CLI. Keep public Python imports available to existing callers."""
from __future__ import annotations

import http.client
import logging
import signal
import sys
import threading

from ecoflow_exporter.build_info import VERSION
from ecoflow_exporter.cloud import CloudAPI, CloudError, transport_error_code
from ecoflow_exporter.collector import Collector
from ecoflow_exporter.config import BasicAuthError, Config, ConfigError, ServerConfig
from ecoflow_exporter.sessions import SessionPool, SessionPoolFull, SessionPoolStopped, config_fingerprint
from ecoflow_exporter.web import healthcheck, http_server

__all__ = [
    "VERSION", "BasicAuthError", "CloudAPI", "CloudError", "Collector", "Config", "ConfigError",
    "ServerConfig", "SessionPool", "SessionPoolFull", "SessionPoolStopped", "config_fingerprint",
    "healthcheck", "http_server", "main", "transport_error_code",
]

LOG = logging.getLogger("ecoflow_exporter")


def main():
    if sys.argv[1:2] == ["--generate-tls"]:
        from scripts.generate_tls import main as generate_tls
        return generate_tls(sys.argv[2:], container=True)
    if sys.argv[1:] not in ([], ["--healthcheck"]):
        print("Usage: exporter.py [--healthcheck | --generate-tls [--help]]", file=sys.stderr)
        return 2
    try:
        settings = ServerConfig.from_env()
        if sys.argv[1:] == ["--healthcheck"]:
            try:
                return healthcheck(settings)
            except (OSError, ValueError, http.client.HTTPException):
                return 1
    except ConfigError as exc:
        print(f"Configuration error: {exc}", flush=True)
        return 2
    logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(message)s")
    pool = SessionPool(settings)
    try:
        server = http_server(pool, settings.listen, settings.port)
    except ConfigError as exc:
        LOG.error("Configuration error: %s", exc)
        return 2
    except OSError:
        LOG.error("Cannot bind exporter HTTP port")
        return 2
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda signum, frame: pool.stop_event.set())
    pool.start()
    http_thread = threading.Thread(target=server.serve_forever, name="metrics-http", daemon=True)
    http_thread.start()
    LOG.info("EcoFlow exporter %s listening on port %d (%s)", VERSION, settings.port,
             "HTTPS" if server.tls else "HTTP")
    if not server.tls:
        LOG.warning("HTTP Basic credentials are unencrypted by HTTP. Verify the network or tunnel is trusted.")
    if settings.allow_legacy_query:
        LOG.warning("Legacy query credentials enabled. Migrate to Basic Auth and disable this option.")
    try:
        while not pool.stop_event.wait(1):
            pass
    finally:
        pool.stop_event.set()
        server.shutdown()
        server.server_close()
        pool.stop()
        http_thread.join(timeout=2)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
