"""Parse process settings once and validate target credentials independently."""
from __future__ import annotations

from dataclasses import dataclass, field
import os
import re


_CN_HOST = "api-cn.ecoflow.com"
API_HOSTS = frozenset({_CN_HOST, "api.ecoflow.com", "api-e.ecoflow.com"})
MAX_DEVICE_SESSIONS = 1024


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


def _api_host(value: str) -> str:
    host = value.strip().lower()
    if host not in API_HOSTS:
        raise ConfigError("ECOFLOW_API_HOST 不在支援的 EcoFlow API 主機清單。")
    return host


def _runtime_options(env: dict) -> dict:
    """Only the fields shared by the standalone target and the HTTP server."""
    level = env.get("LOG_LEVEL", ServerConfig.log_level).upper()
    if level not in {"DEBUG", "INFO", "WARNING", "ERROR"}:
        raise ConfigError("LOG_LEVEL 必須為 DEBUG／INFO／WARNING／ERROR。")
    minimum = env_int("ECOFLOW_RECONNECT_MIN_SECONDS", ServerConfig.reconnect_min_seconds, 1, 3600, env)
    maximum = env_int("ECOFLOW_RECONNECT_MAX_SECONDS", ServerConfig.reconnect_max_seconds, 1, 86400, env)
    if minimum > maximum:
        raise ConfigError("重連最短等待時間不可大於最長等待時間。")
    return dict(
        api_host=_api_host(env.get("ECOFLOW_API_HOST", ServerConfig.api_host)),
        listen=env.get("EXPORTER_LISTEN", ServerConfig.listen),
        port=env_int("EXPORTER_PORT", ServerConfig.port, 1, 65535, env),
        stale_seconds=env_int("ECOFLOW_STALE_SECONDS", ServerConfig.stale_seconds, 10, 3600, env),
        read_cooldown_seconds=env_int("ECOFLOW_READ_COOLDOWN_SECONDS", ServerConfig.read_cooldown_seconds, 5, 3600, env),
        reconnect_min_seconds=minimum,
        reconnect_max_seconds=maximum,
        auth_retry_seconds=env_int("ECOFLOW_AUTH_RETRY_SECONDS", ServerConfig.auth_retry_seconds, 30, 86400, env),
        mqtt_credential_ttl_seconds=env_int("ECOFLOW_MQTT_CREDENTIAL_TTL_SECONDS",
                                            ServerConfig.mqtt_credential_ttl_seconds, 0, 604800, env),
        log_level=level,
    )


@dataclass(frozen=True)
class ServerConfig:
    """Global server settings, independent of all account and device data."""

    api_host: str = _CN_HOST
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
    mqtt_credential_ttl_seconds: int = 86400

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
        return cls(
            **_runtime_options(env),
            session_ttl_seconds=env_int("ECOFLOW_SESSION_TTL_SECONDS", cls.session_ttl_seconds, 30, 86400, env),
            max_sessions=env_int("ECOFLOW_MAX_SESSIONS", cls.max_sessions, 1, MAX_DEVICE_SESSIONS, env),
            allow_legacy_query=legacy,
            tls_cert_file=cert,
            tls_key_file=key,
        )


@dataclass(frozen=True)
class Config:
    """One device, its login credentials and immutable collector settings."""

    account: str = field(repr=False)
    password: str = field(repr=False)
    sn: str = field(repr=False)
    device_name: str = "river3"
    api_host: str = ServerConfig.api_host
    listen: str = ServerConfig.listen
    port: int = ServerConfig.port
    stale_seconds: int = ServerConfig.stale_seconds
    read_cooldown_seconds: int = ServerConfig.read_cooldown_seconds
    reconnect_min_seconds: int = ServerConfig.reconnect_min_seconds
    reconnect_max_seconds: int = ServerConfig.reconnect_max_seconds
    auth_retry_seconds: int = ServerConfig.auth_retry_seconds
    log_level: str = ServerConfig.log_level
    mqtt_credential_ttl_seconds: int = ServerConfig.mqtt_credential_ttl_seconds

    @classmethod
    def _target(cls, account: str, password: str, sn: str, device_name: str, api_host: str, **runtime):
        # The host was allowlisted by the caller. Never trim or normalize the password.
        sn = sn.strip().upper()
        if not re.fullmatch(r"[A-Z0-9]{8,40}", sn):
            raise ConfigError("ECOFLOW_SN 必須為 8–40 位英數字。")
        account = account.strip().replace(" ", "")
        if api_host == _CN_HOST:
            account = account.removeprefix("+86")
            if not re.fullmatch(r"[0-9]{11}", account):
                raise ConfigError("中國區 ECOFLOW_ACCOUNT 必須為 11 位手機號。")
        elif not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", account):
            raise ConfigError("此區域的 ECOFLOW_ACCOUNT 必須為 email。")
        name = device_name.strip()
        if not name or len(name) > 64 or any(ord(c) < 32 for c in name):
            raise ConfigError("ECOFLOW_DEVICE_NAME 必須為 1–64 位可顯示文字。")
        return cls(account, password, sn, name, api_host, **runtime)

    @classmethod
    def from_env(cls, env=None):
        """Standalone tools may load credentials directly or through *_FILE."""
        env = os.environ if env is None else env
        return cls._target(
            account=env_secret("ECOFLOW_ACCOUNT", env),
            password=env_secret("ECOFLOW_PASSWORD", env),
            sn=env_secret("ECOFLOW_SN", env),
            device_name=env.get("ECOFLOW_DEVICE_NAME", cls.device_name),
            **_runtime_options(env),
        )

    @classmethod
    def from_probe(cls, params: dict, settings: ServerConfig):
        """Use request credentials only. Never consult process settings or secret files."""
        account, password, sn = params.get("account"), params.get("password"), params.get("sn")
        if not account or not password or not sn:
            raise ConfigError("/probe 需要 account、password 和 sn。")
        if len(password.encode("utf-8")) > 4096:
            raise ConfigError("/probe password 超出大小限制。")
        target = cls._target(
            account, password, sn,
            device_name=params.get("device_name", cls.device_name),
            api_host=_api_host(params.get("api_host", settings.api_host)),
            listen=settings.listen,
            port=settings.port,
            stale_seconds=settings.stale_seconds,
            read_cooldown_seconds=settings.read_cooldown_seconds,
            reconnect_min_seconds=settings.reconnect_min_seconds,
            reconnect_max_seconds=settings.reconnect_max_seconds,
            auth_retry_seconds=settings.auth_retry_seconds,
            mqtt_credential_ttl_seconds=settings.mqtt_credential_ttl_seconds,
            log_level=settings.log_level,
        )
        if "device_name" in params:
            alias = "".join(target.device_name.casefold().split())
            if target.sn.casefold() in alias or target.account.casefold() in alias or password in target.device_name:
                raise ConfigError("請使用不含設備憑據的別名。")
        return target
