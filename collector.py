"""Per-device MQTT lifecycle and live telemetry, independent of HTTP scrapes."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
import logging
import random
import ssl
import threading
import time

import paho.mqtt.client as mqtt

from cloud import CloudAPI, CloudError, transport_error_code
from config import Config
from metrics import core_reading, snapshot_ready
from protocol import DeviceDecoder, app_client_id, read_request
from recovery import AC_FLAG_KEYS, SOC_KEYS, ReadRecovery, valid_flag, valid_soc

LOG = logging.getLogger("ecoflow_exporter")


@dataclass
class SessionResult:
    """Keep the original retry decision separate from the diagnostic cause."""

    failure: str = "connect_failed"
    established: bool = False
    auth: bool = False
    rejections: dict[str, int] = field(default_factory=dict)
    recorded: bool = field(default=False, init=False, compare=False, repr=False)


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
        self.client_id = None
        self.thread = threading.Thread(target=self._run, name="ecoflow-collector", daemon=True)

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
            self.subscribed_at = None
            self.phase = "disconnected"
            # Values from an old MQTT session must never become current merely
            # because a reconnect succeeds. Keep the historical receive gauge.
            self.values.clear()
            self.ac_events.break_continuity()

    def _finish_session(self, result: SessionResult):
        # A rejection can be followed immediately by on_disconnect. Publish the
        # state, details and counters together, once per attempt, even if the
        # supervisor is still asleep or the client never calls on_disconnect.
        with self.lock:
            if result.recorded:
                return
            result.recorded = True
            self._reset_connection()
            if self.stop_event.is_set():
                return
            rejected = result.failure in {"connect_rejected", "subscription_rejected"}
            self._record_failure(result.failure, result.rejections if rejected else None)
            if result.auth:
                self.counters["auth_errors"] += 1

    def _session(self, uid, certification):
        host, port, username, password = certification
        done, outcome = threading.Event(), SessionResult()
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
            self.phase = "connecting"
        topic = f"/app/device/property/{self.config.sn}"
        get_topic = f"/app/{uid}/{self.config.sn}/thing/property/get"
        reply_topic = get_topic + "_reply"

        def on_connect(c, userdata, flags, reason, properties):
            if reason.is_failure:
                outcome.auth = reason.value in {134, 135}
                outcome.failure = "connect_rejected"
                outcome.rejections["connect"] = reason.value
                self._finish_session(outcome)
                LOG.warning("MQTT connection rejected code=%d", reason.value)
                done.set()
                return
            with self.lock:
                self.connected = True
                self.phase = "subscribing"
            outcome.failure = "subscription_failed"
            c.subscribe([(topic, 1), (reply_topic, 1)])

        def on_subscribe(c, userdata, mid, reasons, properties):
            success = bool(reasons) and all(not reason.is_failure for reason in reasons)
            with self.lock:
                self.subscribed = success
                if success:
                    self.subscribed_at = self.clock()
                    # A broker may send live data before acknowledging the subscription.
                    self._update_success_locked(self.subscribed_at)
            if success:
                outcome.established = True
                outcome.failure = "disconnected"
                LOG.info("Cloud subscription ready")
            else:
                outcome.auth = True
                outcome.failure = "subscription_rejected"
                # The SUBACK entries correspond to the requested topics in order.
                # Never write the topics themselves, since they contain SN and UID.
                for operation, result in zip(("property", "get_reply"), reasons or (), strict=False):
                    if result.is_failure:
                        outcome.rejections[operation] = result.value
                        LOG.warning("Cloud subscription rejected operation=%s code=%d", operation, result.value)
                if not outcome.rejections:
                    LOG.warning("Cloud subscription rejected without a usable reason code")
                self._finish_session(outcome)
                done.set()

        def on_disconnect(c, userdata, flags, reason, properties):
            self._finish_session(outcome)
            done.set()

        def on_message(c, userdata, message):
            if done.is_set():
                return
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
                return outcome
            client.connect(host, port, keepalive=30)
            if self.stop_event.is_set():
                return outcome
            client.loop_start()
            loop_started = True
            while not self.stop_event.is_set() and not done.is_set():
                # A live update can change both the need for a read and whether
                # this device still has a compatible protocol. Queue atomically.
                with self.lock:
                    if self.stop_event.is_set() or done.is_set():
                        break
                    now = self.monotonic()
                    if not self.subscribed and now - started > 30:
                        outcome.failure = "subscription_timeout" if self.connected else "connect_timeout"
                        LOG.warning("MQTT timeout stage=%s", outcome.failure)
                        break
                    reason = recovery.request_reason(now, self.recovery_snapshot()) if self.subscribed else None
                    if reason:
                        self.counters["reads_no_data" if reason == "no_data" else "reads_stale"] += 1
                        self.last_read_timestamp, self.last_read_reason = self.clock(), reason
                        result = client.publish(get_topic, read_request("protobuf"), qos=1, retain=False)
                if reason:
                    if result.rc != mqtt.MQTT_ERR_SUCCESS:
                        with self.lock:
                            self.counters["read_errors"] += 1
                        LOG.warning("Read request enqueue failed")
                    else:
                        LOG.info("Read request trigger=%s", reason)
                self.stop_event.wait(0.5)
        except (OSError, ValueError) as exc:
            if outcome.failure == "connect_failed" and isinstance(exc, TimeoutError):
                outcome.failure = "connect_timeout"
            LOG.warning("MQTT transport failed code=%s", transport_error_code(exc))
        finally:
            try:
                client.disconnect()
            except Exception:
                pass
            if loop_started:
                client.loop_stop()
        return outcome

    def _run(self):
        cfg = self.config
        token = uid = certification = None
        delay, last_cert = cfg.reconnect_min_seconds, None
        reconnect_reason = None
        while not self.stop_event.is_set():
            stage = "internal"
            try:
                if certification is None:
                    if token is None:
                        stage = "login"
                        with self.lock:
                            self.counters["login_attempts"] += 1
                            self.phase = "login"
                        token, uid = self.api.login()
                        with self.lock:
                            self.login_ok = True
                        LOG.info("App login succeeded")
                    if self.stop_event.is_set():
                        break
                    stage = "certification"
                    with self.lock:
                        self.counters["cert_refreshes"] += 1
                        self.phase = "certification"
                    certification = self.api.certification(token, uid)
                    last_cert = self.monotonic()
                    LOG.info("MQTT credentials obtained")
                if self.stop_event.is_set():
                    break
                if reconnect_reason is not None:
                    with self.lock:
                        self.counters["reconnects"] += 1
                        self.reconnects_by_reason[reconnect_reason] += 1
                stage = "mqtt"
                result = self._session(uid, certification)
                if self.stop_event.is_set():
                    break
                reconnect_reason = result.failure
                self._finish_session(result)
                if result.established:
                    delay = cfg.reconnect_min_seconds
                if result.auth:
                    certification = None
                    # Refresh certificates on explicit authorization rejection;
                    # throttle a newly issued certificate that was rejected too.
                    wait = max(0, cfg.auth_retry_seconds - (self.monotonic() - last_cert))
                    LOG.warning("MQTT request rejected reason=%s refresh_delay_seconds=%.0f", result.failure, wait)
                else:
                    wait = delay + random.uniform(0, min(delay * 0.2, 5))
                    delay = min(cfg.reconnect_max_seconds, delay * 2)
                    LOG.warning("Cloud disconnected; reconnect in %.1fs", wait)
            except CloudError as exc:
                if self.stop_event.is_set():
                    break
                with self.lock:
                    self._record_failure(f"{stage}_failed" if stage in ("login", "certification") else "internal_error")
                    if exc.auth:
                        self.counters["auth_errors"] += 1
                        self.login_ok = False
                LOG.warning("Cloud request failed stage=%s code=%s", exc.stage, exc.code)
                if exc.auth:
                    token = uid = certification = None
                    wait = cfg.auth_retry_seconds
                else:
                    wait = delay
                    delay = min(cfg.reconnect_max_seconds, delay * 2)
            except Exception as exc:
                # Never log a raw exception string, response, topic, or traceback.
                LOG.error("Collector failure type=%s", type(exc).__name__)
                self._reset_connection()
                if self.stop_event.is_set():
                    break
                if stage == "mqtt":
                    reconnect_reason = "internal_error"
                self._record_failure(f"{stage}_failed" if stage in ("login", "certification") else "internal_error")
                wait = cfg.reconnect_max_seconds
            self.stop_event.wait(wait)
