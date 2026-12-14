#!/usr/bin/env python3
"""Background EcoFlow RIVER 3 cloud collector with a vmagent scrape endpoint."""
from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass, field
import hashlib
import hmac
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import os
from pathlib import Path
import random
import re
import signal
import socket
import ssl
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import paho.mqtt.client as mqtt

from metrics import render_metrics, snapshot_ready
from protocol import app_client_id, decode_message, read_request
from recovery import AC_FLAG_KEYS, ReadRecovery, valid_flag

VERSION = "0.2.0"
LOG = logging.getLogger("ecoflow_exporter")
API_HOSTS = {"api-cn.ecoflow.com", "api.ecoflow.com", "api-e.ecoflow.com"}
_SESSION_HASH_KEY = os.urandom(32)


class ConfigError(ValueError):
    pass


class BasicAuthError(ValueError):
    """Missing or malformed Authorization. Never include request data."""


def env_secret(name: str, env: dict) -> str:
    direct, filename = env.get(name), env.get(name + "_FILE")
    if direct is not None and filename is not None:
        raise ConfigError(f"{name} 和 {name}_FILE 不可同時設定。")
    if filename is not None:
        try:
            with open(filename, "rb") as stream:
                raw = stream.read(65_537)
            if len(raw) > 65_536:
                raise ConfigError(f"{name}_FILE 超出大小限制。")
            direct = raw.decode("utf-8")
        except (OSError, UnicodeError):
            raise ConfigError(f"無法讀取 {name}_FILE。") from None
    if direct is None or direct == "":
        raise ConfigError(f"缺少 {name} 或 {name}_FILE。")
    return direct


def env_bool(name: str, default: bool, env: dict) -> bool:
    if name not in env:
        return default
    value = env[name].lower()
    if value not in {"true", "false", "1", "0"}:
        raise ConfigError(f"{name} 必須是 true／false 或 1／0。")
    return value in {"true", "1"}


def env_int(name: str, default: int, low: int, high: int, env: dict) -> int:
    try:
        value = int(env.get(name, default))
    except (TypeError, ValueError):
        raise ConfigError(f"{name} 必須是整數。") from None
    if not low <= value <= high:
        raise ConfigError(f"{name} 必須介於 {low}–{high}。")
    return value


@dataclass(frozen=True)
class Config:
    account: str = field(repr=False)
    password: str = field(repr=False)
    sn: str = field(repr=False)
    device_name: str = "river3"
    api_host: str = "api-cn.ecoflow.com"
    listen: str = "0.0.0.0"
    port: int = 9098
    stale_seconds: int = 120
    read_cooldown_seconds: int = 30
    reconnect_min_seconds: int = 5
    reconnect_max_seconds: int = 300
    auth_retry_seconds: int = 300
    log_level: str = "INFO"

    @classmethod
    def from_env(cls, env=None):
        env = os.environ if env is None else env
        account = env_secret("ECOFLOW_ACCOUNT", env).strip().replace(" ", "")
        password = env_secret("ECOFLOW_PASSWORD", env)  # Preserve every password byte.
        sn = env_secret("ECOFLOW_SN", env).strip().upper()
        host = env.get("ECOFLOW_API_HOST", "api-cn.ecoflow.com").strip().lower()
        if host not in API_HOSTS:
            raise ConfigError("ECOFLOW_API_HOST 不在支援的 EcoFlow API 主機清單。")
        if not re.fullmatch(r"[A-Z0-9]{8,40}", sn):
            raise ConfigError("ECOFLOW_SN 必須為 8–40 位英數字。")
        if host == "api-cn.ecoflow.com":
            account = account.removeprefix("+86")
            if not re.fullmatch(r"[0-9]{11}", account):
                raise ConfigError("中國區 ECOFLOW_ACCOUNT 必須為 11 位手機號。")
        elif not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", account):
            raise ConfigError("此區域的 ECOFLOW_ACCOUNT 必須為 email。")
        name = env.get("ECOFLOW_DEVICE_NAME", "river3").strip()
        if not name or len(name) > 64 or any(ord(c) < 32 for c in name):
            raise ConfigError("ECOFLOW_DEVICE_NAME 必須為 1–64 位可顯示文字。")
        level = env.get("LOG_LEVEL", "INFO").upper()
        if level not in {"DEBUG", "INFO", "WARNING", "ERROR"}:
            raise ConfigError("LOG_LEVEL 必須為 DEBUG／INFO／WARNING／ERROR。")
        result = cls(
            account, password, sn, name, host,
            env.get("EXPORTER_LISTEN", "0.0.0.0"),
            env_int("EXPORTER_PORT", 9098, 1, 65535, env),
            env_int("ECOFLOW_STALE_SECONDS", 120, 10, 3600, env),
            env_int("ECOFLOW_READ_COOLDOWN_SECONDS", 30, 5, 3600, env),
            env_int("ECOFLOW_RECONNECT_MIN_SECONDS", 5, 1, 3600, env),
            env_int("ECOFLOW_RECONNECT_MAX_SECONDS", 300, 1, 86400, env),
            env_int("ECOFLOW_AUTH_RETRY_SECONDS", 300, 30, 86400, env), level,
        )
        if result.reconnect_min_seconds > result.reconnect_max_seconds:
            raise ConfigError("重連最短等待時間不可大於最長等待時間。")
        return result

    @classmethod
    def from_probe(cls, params: dict, settings: "ServerConfig"):
        """Build a target config from one /probe request without using process env credentials."""
        account = params.get("account")
        password = params.get("password")
        sn = params.get("sn")
        if account is None or password is None or sn is None:
            raise ConfigError("/probe 需要 account、password 和 sn。")
        if len(password.encode("utf-8")) > 4096:
            raise ConfigError("/probe password 超出大小限制。")
        env = {
            "ECOFLOW_ACCOUNT": account,
            "ECOFLOW_PASSWORD": password,
            "ECOFLOW_SN": sn,
            "ECOFLOW_DEVICE_NAME": params.get("device_name", "river3"),
            "ECOFLOW_API_HOST": params.get("api_host", settings.api_host),
            "EXPORTER_LISTEN": settings.listen,
            "EXPORTER_PORT": settings.port,
            "ECOFLOW_STALE_SECONDS": settings.stale_seconds,
            "ECOFLOW_READ_COOLDOWN_SECONDS": settings.read_cooldown_seconds,
            "ECOFLOW_RECONNECT_MIN_SECONDS": settings.reconnect_min_seconds,
            "ECOFLOW_RECONNECT_MAX_SECONDS": settings.reconnect_max_seconds,
            "ECOFLOW_AUTH_RETRY_SECONDS": settings.auth_retry_seconds,
            "LOG_LEVEL": settings.log_level,
        }
        return cls.from_env(env)


@dataclass(frozen=True)
class ServerConfig:
    api_host: str = "api-cn.ecoflow.com"
    listen: str = "0.0.0.0"
    port: int = 9098
    stale_seconds: int = 120
    read_cooldown_seconds: int = 30
    reconnect_min_seconds: int = 5
    reconnect_max_seconds: int = 300
    auth_retry_seconds: int = 300
    session_ttl_seconds: int = 300
    max_sessions: int = 16
    log_level: str = "INFO"
    allow_legacy_query: bool = False
    tls_cert_file: str = ""
    tls_key_file: str = ""

    @classmethod
    def from_env(cls, env=None):
        env = os.environ if env is None else env
        legacy = env_bool("EXPORTER_ALLOW_LEGACY_QUERY", False, env)
        cert = env.get("EXPORTER_TLS_CERT_FILE", "")
        key = env.get("EXPORTER_TLS_KEY_FILE", "")
        # Keep existing deployments that set both paths without an explicit switch.
        enabled = env_bool("EXPORTER_TLS_ENABLED", bool(cert or key), env)
        if not enabled:
            cert = key = ""
        elif not cert and not key:
            cert, key = "/run/exporter-tls/tls.crt", "/run/exporter-tls/tls.key"
        elif not cert or not key:
            raise ConfigError("EXPORTER_TLS_CERT_FILE 和 EXPORTER_TLS_KEY_FILE 必須一起設定。")
        host = env.get("ECOFLOW_API_HOST", "api-cn.ecoflow.com").strip().lower()
        if host not in API_HOSTS:
            raise ConfigError("ECOFLOW_API_HOST 不在支援的 EcoFlow API 主機清單。")
        level = env.get("LOG_LEVEL", "INFO").upper()
        if level not in {"DEBUG", "INFO", "WARNING", "ERROR"}:
            raise ConfigError("LOG_LEVEL 必須為 DEBUG／INFO／WARNING／ERROR。")
        result = cls(
            host, env.get("EXPORTER_LISTEN", "0.0.0.0"),
            env_int("EXPORTER_PORT", 9098, 1, 65535, env),
            env_int("ECOFLOW_STALE_SECONDS", 120, 10, 3600, env),
            env_int("ECOFLOW_READ_COOLDOWN_SECONDS", 30, 5, 3600, env),
            env_int("ECOFLOW_RECONNECT_MIN_SECONDS", 5, 1, 3600, env),
            env_int("ECOFLOW_RECONNECT_MAX_SECONDS", 300, 1, 86400, env),
            env_int("ECOFLOW_AUTH_RETRY_SECONDS", 300, 30, 86400, env),
            env_int("ECOFLOW_SESSION_TTL_SECONDS", 300, 30, 86400, env),
            env_int("ECOFLOW_MAX_SESSIONS", 16, 1, 1024, env), level,
            allow_legacy_query=legacy, tls_cert_file=cert, tls_key_file=key,
        )
        if result.reconnect_min_seconds > result.reconnect_max_seconds:
            raise ConfigError("重連最短等待時間不可大於最長等待時間。")
        return result


class CloudError(RuntimeError):
    def __init__(self, stage: str, code: str = "unknown", auth: bool = False):
        # Only controlled stage names and a bounded code may reach logs.
        code = str(code)
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,20}", code):
            code = "unknown"
        self.stage, self.code, self.auth = stage, code, auth
        super().__init__(f"stage={stage} code={code}")


def transport_error_code(exc: BaseException) -> str:
    """Classify transport failures without exposing URL, broker or credentials."""
    reason = exc.reason if isinstance(exc, urllib.error.URLError) else exc
    if isinstance(reason, ssl.SSLCertVerificationError):
        return "tls_certificate"
    if isinstance(reason, ssl.SSLError):
        return "tls"
    if isinstance(reason, socket.gaierror):
        return "dns"
    if isinstance(reason, TimeoutError):
        return "timeout"
    return "network"


class CloudAPI:
    def __init__(self, config: Config):
        self.config = config
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, hdrs, newurl):
                return None
        self.opener = urllib.request.build_opener(
            NoRedirect(), urllib.request.HTTPSHandler(context=ssl.create_default_context()))

    def request(self, stage: str, path: str, *, data=None, token=None, query=None):
        url = f"https://{self.config.api_host}{path}"
        if query:
            url += "?" + urllib.parse.urlencode(query)
        headers = {"Accept": "application/json", "lang": "zh_CN"}
        if token is not None:
            headers["Authorization"] = "Bearer " + token
        if data is not None:
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(url, data=None if data is None else json.dumps(data).encode(), headers=headers)
        try:
            with self.opener.open(request, timeout=20) as response:
                raw = response.read(2_000_001)
        except urllib.error.HTTPError as exc:
            raise CloudError(stage, f"http_{exc.code}", exc.code in {401, 403, 429}) from None
        except OSError as exc:
            raise CloudError(stage, transport_error_code(exc)) from None
        if len(raw) > 2_000_000:
            raise CloudError(stage, "oversize")
        try:
            result = json.loads(raw)
        except (ValueError, UnicodeError):
            raise CloudError(stage, "invalid_json") from None
        if not isinstance(result, dict):
            raise CloudError(stage, "invalid_shape")
        if str(result.get("code")) != "0":
            raise CloudError(stage, result.get("code", "missing_code"), auth=True)
        return result.get("data")

    def login(self) -> tuple[str, str]:
        cfg = self.config
        payload = {"password": base64.b64encode(cfg.password.encode()).decode(),
                   "scene": "IOT_APP", "appVersion": "1.0.0", "userType": "ECOFLOW",
                   "oauth": {"bundleId": "com.ef.EcoFlow"}}
        payload["phone" if cfg.api_host == "api-cn.ecoflow.com" else "email"] = cfg.account
        data = self.request("login", "/auth/login", data=payload)
        try:
            token, uid = data["token"], str(data["user"]["userId"])
        except (KeyError, TypeError):
            raise CloudError("login", "missing_credentials", auth=True) from None
        if not isinstance(token, str) or not token or not uid.isascii() or not uid.isdigit():
            raise CloudError("login", "invalid_credentials", auth=True)
        return token, uid

    def certification(self, token: str, uid: str) -> tuple[str, int, str, str]:
        data = self.request("certification", "/iot-auth/app/certification", token=token, query={"userId": uid})
        if not isinstance(data, dict):
            raise CloudError("certification", "invalid_shape")
        host = str(data.get("url", "")).lower().rstrip(".")
        if "://" in host:
            url = urllib.parse.urlsplit(host)
            if url.scheme not in {"mqtts", "ssl", "tls"} or url.username or url.path not in {"", "/"} or url.query or url.fragment:
                raise CloudError("certification", "invalid_broker")
            host = url.hostname or ""
        if not host.endswith(".ecoflow.com") or not re.fullmatch(r"[a-z0-9.-]+", host):
            raise CloudError("certification", "invalid_broker")
        try:
            port = int(data.get("port", 8883))
        except (TypeError, ValueError):
            raise CloudError("certification", "invalid_port") from None
        username, password = data.get("certificateAccount"), data.get("certificatePassword")
        if not 1 <= port <= 65535 or port in {80, 1883}:
            raise CloudError("certification", "invalid_port")
        if not isinstance(username, str) or not username or not isinstance(password, str) or not password:
            raise CloudError("certification", "missing_mqtt_credentials")
        return host, port, username, password


@dataclass
class _ACEvents:
    """A single collector's observed AC transitions. Access under the collector lock."""

    outages: int = 0
    restores: int = 0
    last_outage: float | None = None
    last_restore: float | None = None
    last_duration: float | None = None
    _previous: tuple[float, float, float] | None = None
    _started: float | None = None

    def break_continuity(self):
        # Preserve completed history, but never pair readings across a blind interval.
        self._previous = None
        self._started = None

    def observe(self, raw, now: float, tick: float, stale: float):
        flag = valid_flag(raw)
        if flag is None:
            self.break_continuity()
            return

        previous = self._previous
        self._previous = (flag, now, tick)
        if previous is None:
            return
        before, received_at, previous_tick = previous
        if not (0 <= now - received_at <= stale and 0 <= tick - previous_tick <= stale):
            self._started = None
            return
        if flag == before:
            return

        if flag == 0:
            self.outages += 1
            self.last_outage = now
            self._started = tick
            self.last_duration = None
        else:
            self.restores += 1
            self.last_restore = now
            self.last_duration = None if self._started is None else tick - self._started
            self._started = None


class Collector:
    def __init__(self, config: Config, *, api=None, clock=time.time, monotonic=time.monotonic,
                 mqtt_factory=mqtt.Client):
        self.config, self.api = config, api or CloudAPI(config)
        self.clock, self.monotonic, self.mqtt_factory = clock, monotonic, mqtt_factory
        self.lock, self.stop_event = threading.RLock(), threading.Event()
        self.connected = self.subscribed = self.login_ok = False
        self.values = {}
        self.ac_events = _ACEvents()
        self.last_live_timestamp = self.last_read_timestamp = self.last_read_reason = None
        self.counters = {key: 0 for key in (
            "messages", "decoded_live", "cached", "decode_errors", "reads_no_data",
            "reads_stale", "read_errors", "reconnects", "auth_errors", "login_attempts",
            "cert_refreshes", "connection_attempts")}
        self.client_id = None
        self.thread = threading.Thread(target=self._run, name="ecoflow-collector", daemon=True)

    def snapshot(self):
        with self.lock:
            return {"device": self.config.device_name, "connected": self.connected,
                    "subscribed": self.subscribed, "login_ok": self.login_ok,
                    "last_live_timestamp": self.last_live_timestamp, "now": self.clock(),
                    "stale_seconds": self.config.stale_seconds,
                    "values": {key: dict(value) for key, value in self.values.items()},
                    "counters": {**self.counters, "ac_outages": self.ac_events.outages,
                                 "ac_restores": self.ac_events.restores},
                    "ac_last_outage": self.ac_events.last_outage,
                    "ac_last_restore": self.ac_events.last_restore,
                    "ac_last_duration": self.ac_events.last_duration,
                    "last_read_timestamp": self.last_read_timestamp,
                    "last_read_reason": self.last_read_reason}

    def ready(self):
        return snapshot_ready(self.snapshot())

    def receive(self, payload: bytes, *, retained=False, reply=False):
        with self.lock:
            self.counters["messages"] += 1
        try:
            values, _headers, encoding = decode_message(payload)
        except Exception:
            with self.lock:
                self.counters["decode_errors"] += 1
            return
        if encoding in {"unrecognised", "oversize"}:
            with self.lock:
                self.counters["decode_errors"] += 1
        if retained or reply or encoding == "cached_snapshot":
            with self.lock:
                self.counters["cached"] += 1
            return
        if values:
            with self.lock:
                now = self.clock()
                if not (self.connected and self.subscribed):
                    self.ac_events.break_continuity()
                elif AC_FLAG_KEYS[0] in values:
                    self.ac_events.observe(values[AC_FLAG_KEYS[0]], now, self.monotonic(), self.config.stale_seconds)
                self.last_live_timestamp = now
                self.counters["decoded_live"] += 1
                self.values.update({key: {"value": value, "timestamp": now} for key, value in values.items()})

    def recovery_snapshot(self):
        snap = self.snapshot()
        return {"broker_connected": snap["connected"] and snap["subscribed"],
                "fields": {key: {"value": value["value"],
                                 "stale": not 0 <= snap["now"] - value["timestamp"] <= snap["stale_seconds"]}
                           for key, value in snap["values"].items()}}

    def start(self):
        self.thread.start()

    def request_stop(self) -> threading.Thread | None:
        # The worker owns the MQTT socket and disconnects it in _session's
        # finally block. No network I/O or joins while holding the pool lock.
        self.stop_event.set()
        return self.thread if self.thread.is_alive() else None

    def stop(self):
        worker = self.request_stop()
        if worker is not None:
            worker.join(timeout=25)

    def _reset_connection(self):
        with self.lock:
            self.connected = self.subscribed = False
            # Values from an old MQTT session must never become current merely
            # because a reconnect succeeds. Keep the historical receive gauge.
            self.values.clear()
            self.ac_events.break_continuity()

    def _session(self, uid, certification):
        host, port, username, password = certification
        done, outcome = threading.Event(), {"reason": "network", "established": False}
        if self.client_id is None:
            self.client_id = app_client_id(uid)
        client = self.mqtt_factory(callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
                                   client_id=self.client_id, protocol=mqtt.MQTTv311,
                                   reconnect_on_failure=False)
        client.username_pw_set(username, password)
        client.tls_set_context(ssl.create_default_context())
        client.connect_timeout = 20
        with self.lock:
            self.counters["connection_attempts"] += 1
        topic = f"/app/device/property/{self.config.sn}"
        get_topic = f"/app/{uid}/{self.config.sn}/thing/property/get"
        reply_topic = get_topic + "_reply"

        def on_connect(c, userdata, flags, reason, properties):
            if reason.is_failure:
                outcome["reason"] = "auth" if reason.value in {134, 135} else "network"
                LOG.warning("MQTT connection rejected code=%d", reason.value)
                done.set()
                return
            with self.lock:
                self.connected = True
            c.subscribe([(topic, 1), (reply_topic, 1)])

        def on_subscribe(c, userdata, mid, reasons, properties):
            success = bool(reasons) and all(not reason.is_failure for reason in reasons)
            with self.lock:
                self.subscribed = success
            if success:
                outcome["established"] = True
                LOG.info("Cloud subscription ready")
            else:
                outcome["reason"] = "auth"
                LOG.warning("Cloud subscription rejected")
                done.set()

        def on_disconnect(c, userdata, flags, reason, properties):
            self._reset_connection()
            done.set()

        def on_message(c, userdata, message):
            if message.topic == topic:
                self.receive(message.payload, retained=message.retain)
            elif message.topic == reply_topic:
                self.receive(message.payload, retained=message.retain, reply=True)

        client.on_connect, client.on_subscribe = on_connect, on_subscribe
        client.on_disconnect, client.on_message = on_disconnect, on_message
        started, loop_started = self.monotonic(), False
        recovery = ReadRecovery(self.config.read_cooldown_seconds)
        try:
            if self.stop_event.is_set():
                return outcome["reason"], False
            client.connect(host, port, keepalive=30)
            if self.stop_event.is_set():
                return outcome["reason"], False
            client.loop_start()
            loop_started = True
            while not self.stop_event.is_set() and not done.is_set():
                now = self.monotonic()
                with self.lock:
                    subscribed = self.subscribed
                if not subscribed and now - started > 30:
                    LOG.warning("MQTT connection/subscription timeout")
                    break
                reason = recovery.request_reason(now, self.recovery_snapshot()) if subscribed else None
                if reason:
                    with self.lock:
                        self.counters["reads_no_data" if reason == "no_data" else "reads_stale"] += 1
                        self.last_read_timestamp, self.last_read_reason = self.clock(), reason
                    result = client.publish(get_topic, read_request("protobuf"), qos=1, retain=False)
                    if result.rc != mqtt.MQTT_ERR_SUCCESS:
                        with self.lock:
                            self.counters["read_errors"] += 1
                        LOG.warning("Read request enqueue failed")
                    else:
                        LOG.info("Read request trigger=%s", reason)
                self.stop_event.wait(0.5)
        except (OSError, ValueError) as exc:
            LOG.warning("MQTT transport failed code=%s", transport_error_code(exc))
        finally:
            try:
                client.disconnect()
            except Exception:
                pass
            if loop_started:
                client.loop_stop()
            self._reset_connection()
        return outcome["reason"], outcome["established"]

    def _run(self):
        cfg = self.config
        token = uid = certification = None
        delay, last_cert = cfg.reconnect_min_seconds, None
        attempts = 0
        while not self.stop_event.is_set():
            try:
                if certification is None:
                    if token is None:
                        with self.lock:
                            self.counters["login_attempts"] += 1
                        token, uid = self.api.login()
                        with self.lock:
                            self.login_ok = True
                        LOG.info("App login succeeded")
                    if self.stop_event.is_set():
                        break
                    with self.lock:
                        self.counters["cert_refreshes"] += 1
                    certification = self.api.certification(token, uid)
                    last_cert = self.monotonic()
                    LOG.info("MQTT credentials obtained")
                if self.stop_event.is_set():
                    break
                if attempts:
                    with self.lock:
                        self.counters["reconnects"] += 1
                attempts += 1
                reason, established = self._session(uid, certification)
                if self.stop_event.is_set():
                    break
                if established:
                    delay = cfg.reconnect_min_seconds
                if reason == "auth":
                    with self.lock:
                        self.counters["auth_errors"] += 1
                    certification = None
                    # Refresh certificates on explicit authorization rejection;
                    # throttle a newly issued certificate that was rejected too.
                    wait = max(0, cfg.auth_retry_seconds - (self.monotonic() - last_cert))
                    LOG.warning("MQTT authorization rejected; credential refresh delayed %.0fs", wait)
                else:
                    wait = delay + random.uniform(0, min(delay * 0.2, 5))
                    delay = min(cfg.reconnect_max_seconds, delay * 2)
                    LOG.warning("Cloud disconnected; reconnect in %.1fs", wait)
            except CloudError as exc:
                LOG.warning("Cloud request failed stage=%s code=%s", exc.stage, exc.code)
                if exc.auth:
                    with self.lock:
                        self.counters["auth_errors"] += 1
                        self.login_ok = False
                    token = uid = certification = None
                    wait = cfg.auth_retry_seconds
                else:
                    wait = delay
                    delay = min(cfg.reconnect_max_seconds, delay * 2)
            except Exception as exc:
                # Never log a raw exception string, response, topic, or traceback.
                LOG.error("Collector failure type=%s", type(exc).__name__)
                self._reset_connection()
                wait = cfg.reconnect_max_seconds
            self.stop_event.wait(wait)


def config_fingerprint(config: Config) -> str:
    """Return an internal keyed fingerprint without exposing a password verifier."""
    parts = (config.api_host, config.account, config.password, config.sn)
    encoded = b"".join(len(part.encode()).to_bytes(4, "big") + part.encode() for part in parts)
    return hmac.new(_SESSION_HASH_KEY, encoded, hashlib.sha256).hexdigest()


@dataclass
class _SessionEntry:
    collector: Collector
    last_used: float


class SessionPoolFull(RuntimeError):
    pass


class SessionPoolStopped(RuntimeError):
    pass


class SessionPool:
    """Keep one background MQTT collector per credential/device configuration."""

    def __init__(self, settings: ServerConfig, *, collector_factory=Collector, clock=time.monotonic):
        self.settings = settings
        self.collector_factory = collector_factory
        self.clock = clock
        self.lock = threading.RLock()
        self.sessions: dict[str, _SessionEntry] = {}
        self._retiring: set[threading.Thread] = set()
        self.stop_event = threading.Event()
        self.janitor: threading.Thread | None = None
        self.created_total = 0
        self.reused_total = 0
        self.evicted_total = 0
        self.rejected_total = 0

    def start(self):
        with self.lock:
            if self.janitor is None and not self.stop_event.is_set():
                janitor = threading.Thread(target=self._reap_loop, name="ecoflow-session-reaper", daemon=True)
                janitor.start()
                self.janitor = janitor

    def _retire_locked(self, collector: Collector):
        worker = collector.request_stop()
        if worker is not None:
            self._retiring.add(worker)

    def _expire_locked(self, now: float) -> int:
        self._retiring = {worker for worker in self._retiring if worker.is_alive()}
        expired = [key for key, entry in self.sessions.items()
                   if now - entry.last_used >= self.settings.session_ttl_seconds]
        for key in expired:
            self._retire_locked(self.sessions.pop(key).collector)
        self.evicted_total += len(expired)
        return len(expired)

    def get(self, config: Config) -> Collector:
        key = config_fingerprint(config)
        with self.lock:
            if self.stop_event.is_set():
                raise SessionPoolStopped
            now = self.clock()
            entry = self.sessions.get(key)
            if entry is not None and now - entry.last_used < self.settings.session_ttl_seconds:
                entry.last_used = now
                self.reused_total += 1
                return entry.collector
            self._expire_locked(now)
            if len(self.sessions) >= self.settings.max_sessions:
                self.rejected_total += 1
                raise SessionPoolFull
            collector = self.collector_factory(config)
            try:
                if self.stop_event.is_set():
                    raise SessionPoolStopped
                collector.start()
                if self.stop_event.is_set():
                    raise SessionPoolStopped
            except Exception:
                self._retire_locked(collector)
                raise
            self.sessions[key] = _SessionEntry(collector, now)
            self.created_total += 1
            return collector

    def snapshot(self, config: Config) -> dict:
        collector = self.get(config)
        snapshot = collector.snapshot()
        # The session key deliberately excludes device_name; labels are per request.
        snapshot["device"] = config.device_name
        snapshot["probe_success"] = snapshot_ready(snapshot)
        return snapshot

    def reap(self) -> int:
        with self.lock:
            return self._expire_locked(self.clock())

    def metrics(self) -> bytes:
        with self.lock:
            active, created, reused, evicted = len(self.sessions), self.created_total, self.reused_total, self.evicted_total
            rejected = self.rejected_total
        return (
            "# HELP ecoflow_exporter_sessions Active cached MQTT sessions.\n"
            "# TYPE ecoflow_exporter_sessions gauge\n"
            f"ecoflow_exporter_sessions {active}\n"
            "# HELP ecoflow_exporter_sessions_created_total MQTT sessions created.\n"
            "# TYPE ecoflow_exporter_sessions_created_total counter\n"
            f"ecoflow_exporter_sessions_created_total {created}\n"
            "# HELP ecoflow_exporter_sessions_reused_total Probe requests reusing cached MQTT sessions.\n"
            "# TYPE ecoflow_exporter_sessions_reused_total counter\n"
            f"ecoflow_exporter_sessions_reused_total {reused}\n"
            "# HELP ecoflow_exporter_sessions_evicted_total MQTT sessions retired after idle timeout.\n"
            "# TYPE ecoflow_exporter_sessions_evicted_total counter\n"
            f"ecoflow_exporter_sessions_evicted_total {evicted}\n"
            "# HELP ecoflow_exporter_sessions_rejected_total Probe requests rejected because all session slots are in use.\n"
            "# TYPE ecoflow_exporter_sessions_rejected_total counter\n"
            f"ecoflow_exporter_sessions_rejected_total {rejected}\n"
        ).encode()

    def _reap_loop(self):
        interval = min(30.0, max(1.0, self.settings.session_ttl_seconds / 2))
        while not self.stop_event.wait(interval):
            self.reap()

    def stop(self, timeout: float = 25):
        self.stop_event.set()
        deadline = time.monotonic() + timeout
        with self.lock:
            for entry in self.sessions.values():
                self._retire_locked(entry.collector)
            self.sessions.clear()
            workers = list(self._retiring)
            if self.janitor is not None:
                workers.append(self.janitor)
        for worker in workers:
            worker.join(timeout=max(0, deadline - time.monotonic()))
        remaining = sum(worker.is_alive() for worker in workers)
        if remaining:
            LOG.warning("Shutdown deadline reached with %d workers still stopping", remaining)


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
    config = Config.from_probe(params, settings)
    if "device_name" in params:
        alias = "".join(config.device_name.casefold().split())
        if config.sn.casefold() in alias or config.account.casefold() in alias or config.password in config.device_name:
            raise ConfigError("請使用不含設備憑據的別名。")
    return config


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


def http_server(collector_or_pool, host: str, port: int):
    pool = collector_or_pool if isinstance(collector_or_pool, SessionPool) else None
    collector = collector_or_pool if pool is None else None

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
            if path == "/probe" and pool is not None:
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
            elif path == "/metrics" and pool is not None:
                self.reply(200, pool.metrics(), "text/plain; version=0.0.4; charset=utf-8")
            elif path == "/metrics" and collector is not None:
                self.reply(200, render_metrics(collector.snapshot()), "text/plain; version=0.0.4; charset=utf-8")
            elif path == "/healthz":
                alive = ((pool is not None and not pool.stop_event.is_set()) or
                         (collector is not None and collector.thread.is_alive() and not collector.stop_event.is_set()))
                self.reply(200 if alive else 503, b"ok\n" if alive else b"collector stopped\n")
            elif path == "/readyz":
                if pool is not None:
                    with pool.lock:
                        collectors = [entry.collector for entry in pool.sessions.values()]
                    ready = not pool.stop_event.is_set() and any(item.ready() for item in collectors)
                else:
                    ready = collector.ready()
                self.reply(200 if ready else 503, b"ready\n" if ready else b"waiting for fresh SOC and AC flag\n")
            elif path == "/":
                endpoint = b"/probe /healthz /readyz" if pool is not None else b"/metrics /healthz /readyz"
                self.reply(200, b"EcoFlow exporter: " + endpoint + b"\n")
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

    tls = _server_tls(pool.settings) if pool is not None else None
    return _ExporterServer((host, port), Handler, tls)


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
