"""HTTP transport, authentication and local health checks."""
from __future__ import annotations

import base64
import binascii
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import logging
import os
import re
import socket
import ssl
import urllib.parse

from .config import BasicAuthError, Config, ConfigError, ServerConfig
from .metrics import render_metrics
from .sessions import SessionPool, SessionPoolFull, SessionPoolStopped

LOG = logging.getLogger("ecoflow_exporter")


def _query_params(query: str) -> dict:
    parsed = urllib.parse.parse_qs(query, keep_blank_values=True)
    allowed = {"account", "password", "sn", "api_host", "device_name"}
    if not set(parsed) <= allowed:
        raise ConfigError("/probe 包含未知參數。")
    result = {}
    for name, values in parsed.items():
        if len(values) != 1:
            raise ConfigError("/probe 每個參數只能提供一次。")
        result[name] = values[0]
    return result


def _basic_credentials(headers: list[str]) -> dict:
    if len(headers) != 1 or len(headers[0]) > 8192:
        raise BasicAuthError
    scheme, _, token = headers[0].partition(" ")
    if scheme.lower() != "basic":
        raise BasicAuthError
    try:
        decoded = base64.b64decode(token.lstrip(" ").encode("ascii"), validate=True).decode("utf-8")
    except (binascii.Error, UnicodeError):
        raise BasicAuthError from None
    # RFC 7617 reserves the first colon. All subsequent colons belong to the password.
    account, _, password = decoded.partition(":")
    if not account or "|" in account or not password or re.search(r"[\x00-\x1f\x7f]", decoded):
        raise BasicAuthError
    return {"account": account, "password": password}


def _probe_config(query: str, authorization: list[str], settings: ServerConfig) -> Config:
    params = _query_params(query)
    if {"account", "password"}.intersection(params):
        if authorization or not settings.allow_legacy_query:
            raise ConfigError("拒絕在 URL 中傳入設備憑據或混用認證方式。")
    else:
        params.update(_basic_credentials(authorization))
    return Config.from_probe(params, settings)


def _server_tls(settings: ServerConfig) -> ssl.SSLContext | None:
    if not settings.tls_cert_file and not settings.tls_key_file:
        return None
    if not settings.tls_cert_file or not settings.tls_key_file:
        raise ConfigError("TLS 憑證與私鑰必須一起設定。")
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    try:
        context.load_cert_chain(settings.tls_cert_file, settings.tls_key_file, password=b"")
    except (OSError, ValueError):
        raise ConfigError("無法載入 TLS 憑證與私鑰，請檢查格式、匹配及讀取權限。") from None
    return context


def healthcheck(settings: ServerConfig) -> int:
    """Probe the local listener, verifying its certificate even for a private CA."""
    with socket.create_connection(("127.0.0.1", settings.port), timeout=2) as sock:
        if settings.tls_cert_file:
            context = ssl.create_default_context(cafile=settings.tls_cert_file)
            context.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
            # Match the collectors' SAN check. A legacy Common Name alone cannot identify the server.
            context.hostname_checks_common_name = False
            name = os.environ.get("EXPORTER_TLS_SERVER_NAME", "ecoflow-exporter")
            connection = context.wrap_socket(sock, server_hostname=name)
        else:
            connection = sock
        with connection:
            connection.sendall(b"GET /healthz HTTP/1.0\r\nHost: localhost\r\n\r\n")
            with http.client.HTTPResponse(connection) as response:
                response.begin()
                return 0 if response.status == 200 and response.read(16) == b"ok\n" else 1


class _ExporterServer(ThreadingHTTPServer):
    """Keep TLS handshakes in worker threads so one slow peer cannot block accept()."""

    def __init__(self, address, handler, tls):
        self.tls = tls
        super().__init__(address, handler)

    def finish_request(self, request, client_address):
        request.settimeout(10)
        if self.tls is None:
            return super().finish_request(request, client_address)
        try:
            connection = self.tls.wrap_socket(request, server_side=True)
        except OSError:
            return
        with connection:
            super().finish_request(connection, client_address)

    def handle_error(self, request, client_address):
        # The standard traceback may include raw user input or headers.
        LOG.warning("HTTP connection closed while processing request")


def http_server(pool: SessionPool, host: str, port: int):
    class Handler(BaseHTTPRequestHandler):
        def send_error(self, code, message=None, explain=None):
            # BaseHTTPRequestHandler may otherwise reflect raw request data.
            self.close_connection = True
            self.reply(code, b"invalid HTTP request\n")

        def do_GET(self):
            if len(self.path) > 8192:
                self.reply(414, b"request URI too long\n")
                return
            path, _, query = self.path.partition("?")
            if path == "/probe":
                try:
                    config = _probe_config(query, self.headers.get_all("Authorization", []), pool.settings)
                    body = render_metrics(pool.snapshot(config))
                except BasicAuthError:
                    self.reply(401, b"Basic authentication required\n")
                    return
                except ConfigError:
                    self.reply(400, b"invalid probe configuration\n")
                    return
                except SessionPoolFull:
                    self.reply(503, b"session pool full\n")
                    return
                except SessionPoolStopped:
                    self.reply(503, b"exporter stopping\n")
                    return
                except Exception as exc:
                    LOG.error("Probe request failed type=%s", type(exc).__name__)
                    self.reply(503, b"probe unavailable\n")
                    return
                self.reply(200, body, "text/plain; version=0.0.4; charset=utf-8")
            elif path == "/metrics":
                self.reply(200, pool.metrics(), "text/plain; version=0.0.4; charset=utf-8")
            elif path == "/healthz":
                alive = not pool.stop_event.is_set()
                self.reply(200 if alive else 503, b"ok\n" if alive else b"exporter stopped\n")
            elif path == "/readyz":
                ready = pool.ready()
                self.reply(200 if ready else 503, b"ready\n" if ready else b"waiting for fresh SOC and AC flag\n")
            elif path == "/":
                self.reply(200, b"EcoFlow exporter: /probe /metrics /healthz /readyz\n")
            else:
                self.reply(404, b"not found\n")

        def reply(self, status, body, content_type="text/plain; charset=utf-8"):
            self.send_response(status)
            if status == 401:
                self.send_header("WWW-Authenticate", 'Basic realm="EcoFlow", charset="UTF-8"')
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format, *args):
            pass  # Never log arbitrary URLs, headers, or request parameters.

    return _ExporterServer((host, port), Handler, _server_tls(pool.settings))
