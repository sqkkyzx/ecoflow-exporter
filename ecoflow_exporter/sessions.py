"""Lease per-device collectors and share transports within a credential boundary."""
from __future__ import annotations

from dataclasses import dataclass, replace
import hashlib
import hmac
import logging
import os
import threading
import time

from .account import AccountSession
from .build_info import build_metric
from .cloud import CloudAPI
from .collector import Collector
from .config import Config, ServerConfig
from .metrics import snapshot_ready

LOG = logging.getLogger("ecoflow_exporter")
_SESSION_HASH_KEY = os.urandom(32)


def _fingerprint(*parts: str) -> str:
    """Return an internal keyed fingerprint without exposing a password verifier."""
    encoded = b"".join(len(part.encode()).to_bytes(4, "big") + part.encode() for part in parts)
    return hmac.new(_SESSION_HASH_KEY, encoded, hashlib.sha256).hexdigest()


def config_fingerprint(config: Config) -> str:
    return _fingerprint(config.api_host, config.account, config.password, config.sn)


@dataclass
class _SessionEntry:
    collector: Collector
    last_used: float
    account_key: str | None = None


class SessionPoolFull(RuntimeError):
    pass


class SessionPoolStopped(RuntimeError):
    pass


class SessionPool:
    """Capacity and TTL apply to device leases, independent of account count."""

    def __init__(self, settings: ServerConfig, *, collector_factory=None, clock=time.monotonic,
                 api_factory=CloudAPI, mqtt_factory=None):
        self.settings = settings
        self.collector_factory = collector_factory
        self.api_factory, self.mqtt_factory = api_factory, mqtt_factory
        self.clock = clock
        self.lock = threading.RLock()
        self.sessions: dict[str, _SessionEntry] = {}
        self.accounts: dict[str, AccountSession] = {}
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

    def _retire_locked(self, entry: _SessionEntry):
        worker = entry.collector.request_stop()
        if entry.account_key is not None and entry.collector.account.stop_event.is_set():
            self.accounts.pop(entry.account_key, None)
        if worker is not None:
            self._retiring.add(worker)

    def _expire_locked(self, now: float) -> int:
        self._retiring = {worker for worker in self._retiring if worker.is_alive()}
        expired = [key for key, entry in self.sessions.items()
                   if now - entry.last_used >= self.settings.session_ttl_seconds]
        for key in expired:
            self._retire_locked(self.sessions.pop(key))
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
            if self.collector_factory is not None:
                # Standalone/offline collectors own their entire lifecycle.
                entry = _SessionEntry(self.collector_factory(config), now)
            else:
                account_key = _fingerprint(config.api_host, config.account, config.password)
                account = self.accounts.get(account_key)
                if account is None:
                    # The account and its API can outlive the first device lease.
                    identity = replace(config, sn="", device_name="")
                    account = AccountSession(identity, api=self.api_factory(identity), mqtt_factory=self.mqtt_factory)
                entry = _SessionEntry(Collector(config, account=account), now, account_key)
                self.accounts[account_key] = account
            try:
                if self.stop_event.is_set():
                    raise SessionPoolStopped
                entry.collector.start()
                if self.stop_event.is_set():
                    raise SessionPoolStopped
            except Exception:
                self._retire_locked(entry)
                raise
            self.sessions[key] = entry
            self.created_total += 1
            return entry.collector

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

    def ready(self) -> bool:
        # Do not renew idle leases when checking the health of the service.
        with self.lock:
            collectors = [entry.collector for entry in self.sessions.values()]
        return not self.stop_event.is_set() and any(item.ready() for item in collectors)

    def metrics(self) -> bytes:
        with self.lock:
            active, created, reused, evicted = len(self.sessions), self.created_total, self.reused_total, self.evicted_total
            rejected = self.rejected_total
            accounts = len(self.accounts)
            connections = sum(account.connected for account in self.accounts.values())
        return (
            f"{build_metric()}"
            "# HELP ecoflow_exporter_account_sessions Active account sessions including retries.\n"
            "# TYPE ecoflow_exporter_account_sessions gauge\n"
            f"ecoflow_exporter_account_sessions {accounts}\n"
            "# HELP ecoflow_exporter_mqtt_connections Account sessions connected to MQTT.\n"
            "# TYPE ecoflow_exporter_mqtt_connections gauge\n"
            f"ecoflow_exporter_mqtt_connections {connections}\n"
            "# HELP ecoflow_exporter_sessions Active device sessions.\n"
            "# TYPE ecoflow_exporter_sessions gauge\n"
            f"ecoflow_exporter_sessions {active}\n"
            "# HELP ecoflow_exporter_sessions_created_total Device sessions created.\n"
            "# TYPE ecoflow_exporter_sessions_created_total counter\n"
            f"ecoflow_exporter_sessions_created_total {created}\n"
            "# HELP ecoflow_exporter_sessions_reused_total Probe requests reusing device sessions.\n"
            "# TYPE ecoflow_exporter_sessions_reused_total counter\n"
            f"ecoflow_exporter_sessions_reused_total {reused}\n"
            "# HELP ecoflow_exporter_sessions_evicted_total Device sessions retired after idle timeout.\n"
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
                self._retire_locked(entry)
            self.sessions.clear()
            workers = list(self._retiring)
            if self.janitor is not None:
                workers.append(self.janitor)
        for worker in workers:
            worker.join(timeout=max(0, deadline - time.monotonic()))
        remaining = sum(worker.is_alive() for worker in workers)
        if remaining:
            LOG.warning("Shutdown deadline reached with %d workers still stopping", remaining)
