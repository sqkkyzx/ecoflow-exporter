"""Per-device telemetry, diagnostics and recovery across shared MQTT connections."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import logging
import threading
import time

import paho.mqtt.client as mqtt

from .account import AccountSession
from .config import Config
from .metrics import core_reading, snapshot_ready
from .protocol import DeviceDecoder, read_request
from .recovery import AC_FLAG_KEYS, SOC_KEYS, ReadRecovery, valid_flag, valid_soc

LOG = logging.getLogger("ecoflow_exporter")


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
                 mqtt_factory=None, account: AccountSession | None = None):
        self.config, self.clock, self.monotonic = config, clock, monotonic
        self.account = account or AccountSession(config, api=api, monotonic=monotonic, mqtt_factory=mqtt_factory)
        self.lock, self.stop_event = threading.RLock(), threading.Event()
        self.connected = self.subscribed = self.login_ok = False
        self.decoder = DeviceDecoder(config.sn)
        self.values = {}
        self.ac_events = _ACEvents()
        self.last_live_timestamp = self.last_read_timestamp = self.last_read_reason = None
        self.phase = "starting"
        self.subscribed_at = self.last_success_timestamp = None
        self.last_failure = self.last_failure_timestamp = None
        self.consecutive_failures = 0
        self.reconnects_by_reason = Counter()
        self.rejections = {}
        self.counters = {key: 0 for key in (
            "messages", "decoded_live", "cached", "decode_errors", "reads_no_data",
            "reads_stale", "read_errors", "reconnects", "auth_errors", "login_attempts",
            "cert_refreshes", "connection_attempts")}
        self.recovery = ReadRecovery(config.read_cooldown_seconds)
        self.rejected_until = 0
        self.account.attach(self)

    def snapshot(self):
        with self.lock:
            return {"device": self.config.device_name, "connected": self.connected,
                    "device_info": self.decoder.identity.labels(), "can_read": self.decoder.can_read,
                    "subscribed": self.subscribed, "login_ok": self.login_ok,
                    "phase": self.phase, "subscribed_at": self.subscribed_at,
                    "last_success_timestamp": self.last_success_timestamp,
                    "last_failure_timestamp": self.last_failure_timestamp,
                    "last_failure": self.last_failure,
                    "consecutive_failures": self.consecutive_failures,
                    "reconnects_by_reason": dict(self.reconnects_by_reason),
                    "rejections": dict(self.rejections),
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

    def _record_failure(self, reason, rejections=None):
        with self.lock:
            self.phase = self.last_failure = reason
            self.last_failure_timestamp = self.clock()
            self.consecutive_failures += 1
            if rejections is not None:
                self.rejections = dict(rejections)

    def _update_success_locked(self, now):
        if self.connected and self.subscribed:
            _, received_at = core_reading(self.values, now, self.config.stale_seconds)
            if received_at is not None:
                self.last_success_timestamp = received_at
                self.consecutive_failures = 0

    def receive(self, payload: bytes, *, retained=False, reply=False):
        with self.lock:
            if self.stop_event.is_set():
                return
            self.counters["messages"] += 1
            try:
                values, _, encoding = self.decoder.decode(payload, retained=retained, reply=reply)
            except Exception:
                self.counters["decode_errors"] += 1
                return
            if encoding in {"unrecognised", "oversize"}:
                self.counters["decode_errors"] += 1
            if retained or reply or encoding == "cached_snapshot":
                self.counters["cached"] += 1
                return
            if not self.decoder.can_read:
                # A contradictory product hint invalidates previous readings
                # immediately, without manufacturing an AC transition.
                self.values.clear()
                self.ac_events.break_continuity()
                return
            if values:
                now = self.clock()
                if not (self.connected and self.subscribed):
                    self.ac_events.break_continuity()
                elif AC_FLAG_KEYS[0] in values:
                    self.ac_events.observe(values[AC_FLAG_KEYS[0]], now, self.monotonic(), self.config.stale_seconds)
                self.last_live_timestamp = now
                self.counters["decoded_live"] += 1
                self.values.update({key: {"value": value, "timestamp": now} for key, value in values.items()})
                # A power-only packet, an invalid SOC with a valid older fallback,
                # and an HTTP scrape must not advance the success timestamp.
                core_update = (valid_flag(values.get(AC_FLAG_KEYS[0])) is not None or
                               any(valid_soc(values.get(key)) is not None for key in SOC_KEYS))
                if core_update:
                    self._update_success_locked(now)

    def recovery_snapshot(self):
        snap = self.snapshot()
        return {"broker_connected": snap["connected"] and snap["subscribed"],
                "can_read": snap["can_read"],
                "fields": {key: {"value": value["value"],
                                 "stale": not 0 <= snap["now"] - value["timestamp"] <= snap["stale_seconds"]}
                           for key, value in snap["values"].items()}}

    def start(self):
        self.account.start()

    def request_stop(self) -> threading.Thread | None:
        self.stop_event.set()
        worker = self.account.detach(self)
        self._reset_connection()
        return worker

    def stop(self):
        worker = self.request_stop()
        if worker is not None:
            worker.join(timeout=25)

    def _reset_connection(self):
        with self.lock:
            self.connected = self.subscribed = False
            self.subscribed_at = None
            self.phase = "disconnected"
            # Values from an old MQTT session must never become current merely
            # because a reconnect succeeds. Keep the historical receive gauge.
            self.values.clear()
            self.ac_events.break_continuity()

    def subscription_failed(self, failure, rejections=None):
        with self.lock:
            if self.stop_event.is_set():
                return
            self._reset_connection()
            self.connected = True  # The shared broker connection remains usable.
            self._record_failure(failure, rejections)
            if rejections:
                self.counters["auth_errors"] += 1

    def subscription_ready(self):
        with self.lock:
            if self.stop_event.is_set():
                return
            self.subscribed = True
            self.subscribed_at = self.clock()
            # Early live packets retain their actual receipt times.
            self._update_success_locked(self.subscribed_at)

    def get_topic(self, uid):
        return f"/app/{uid}/{self.config.sn}/thing/property/get"

    def recover(self, client, uid, now):
        # Keep the decision and enqueue atomic with model changes and read cooldown.
        with self.lock:
            if self.stop_event.is_set() or not self.subscribed:
                return
            reason = self.recovery.request_reason(now, self.recovery_snapshot())
            if not reason:
                return
            self.counters["reads_no_data" if reason == "no_data" else "reads_stale"] += 1
            self.last_read_timestamp, self.last_read_reason = self.clock(), reason
            try:
                info = client.publish(self.get_topic(uid), read_request("protobuf"), qos=1, retain=False)
                if info.rc == mqtt.MQTT_ERR_SUCCESS:
                    LOG.info("Read request trigger=%s", reason)
                    return info
            except Exception:
                # A local failure must neither escape to peer devices nor echo the topic.
                pass
            self.counters["read_errors"] += 1
            LOG.warning("Read request enqueue failed")
