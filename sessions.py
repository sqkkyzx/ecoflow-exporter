"""Lease and retire independent per-device collectors."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import hmac
import logging
import os
import threading
import time

from build_info import build_metric
from collector import Collector
from config import Config, ServerConfig
from metrics import snapshot_ready

LOG = logging.getLogger("ecoflow_exporter")
_SESSION_HASH_KEY = os.urandom(32)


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

    def ready(self) -> bool:
        # Do not renew idle leases when checking the health of the service.
        with self.lock:
            collectors = [entry.collector for entry in self.sessions.values()]
        return not self.stop_event.is_set() and any(item.ready() for item in collectors)

    def metrics(self) -> bytes:
        with self.lock:
            active, created, reused, evicted = len(self.sessions), self.created_total, self.reused_total, self.evicted_total
            rejected = self.rejected_total
        return (
            f"{build_metric()}"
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
