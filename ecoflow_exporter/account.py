"""One cloud identity, credential cache and MQTT supervisor per account."""
from __future__ import annotations

import logging
import threading
import time
from typing import TYPE_CHECKING

import paho.mqtt.client as mqtt

from .cloud import CloudAPI, CloudError
from .config import Config
from .mqtt_session import Backoff, MQTTConnection, SessionResult
from .protocol import app_client_id

if TYPE_CHECKING:
    from .collector import Collector

LOG = logging.getLogger("ecoflow_exporter")


class AccountSession:
    """The worker owns the socket. HTTP threads only attach or retire devices."""

    def __init__(self, config: Config, *, api=None, monotonic=time.monotonic, mqtt_factory=None):
        self.config = config
        self.api = api if api is not None else CloudAPI(config)
        self.monotonic = monotonic
        self.mqtt_factory = mqtt_factory or mqtt.Client
        self.lock = threading.RLock()
        self.devices: dict[str, Collector] = {}
        self.phase = "starting"
        self.login_ok = self.connected = False
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self.run, name="ecoflow-account", daemon=True)
        self.client_id = None
        self.last_cert = None

    def attach(self, device: Collector):
        with self.lock:
            if (device.config.api_host != self.config.api_host or device.config.account != self.config.account
                    or device.config.password != self.config.password):
                raise ValueError("Device belongs to another account session")
            if self.stop_event.is_set() or device.config.sn in self.devices:
                raise RuntimeError("Cannot attach device to account session")
            device.login_ok = self.login_ok
            device.connected = self.connected
            device.phase = self.phase
            self.devices[device.config.sn] = device

    def start(self):
        with self.lock:
            if self.thread.ident is None:
                self.thread.start()

    def detach(self, device: Collector) -> threading.Thread | None:
        with self.lock:
            if self.devices.get(device.config.sn) is device:
                del self.devices[device.config.sn]
            if self.devices:
                return None
            self.stop_event.set()
            return self.thread if self.thread.is_alive() else None

    def members(self):
        with self.lock:
            return tuple(self.devices.values())

    def _begin(self, phase, counter, reconnect_reason=None):
        with self.lock:
            self.phase = phase
            for device in self.devices.values():
                with device.lock:
                    device.phase = phase
                    device.counters[counter] += 1
                    if reconnect_reason is not None:
                        device.counters["reconnects"] += 1
                        device.reconnects_by_reason[reconnect_reason] += 1

    def _login_status(self, success):
        with self.lock:
            self.login_ok = success
            for device in self.devices.values():
                with device.lock:
                    device.login_ok = success

    def broker_connected(self):
        with self.lock:
            self.connected = True
            self.phase = "subscribing"
            for device in self.devices.values():
                with device.lock:
                    device.connected = True
                    device.phase = self.phase

    def finish(self, result: SessionResult):
        # A rejection, disconnect callback and loop error can end the same attempt.
        with self.lock:
            if result.recorded:
                return
            result.recorded = True
            self.connected = False
            self.phase = result.failure
            for device in self.devices.values():
                with device.lock:
                    device._reset_connection()
                    if self.stop_event.is_set():
                        continue
                    if result.failure == "subscription_rejected":
                        # Every individual SUBACK was already recorded, with its own codes.
                        device.phase = result.failure
                    else:
                        device._record_failure(result.failure, result.rejections)
                        if result.auth:
                            device.counters["auth_errors"] += 1

    def _session(self, uid, certification):
        if self.client_id is None:
            self.client_id = app_client_id(uid)
        client = self.mqtt_factory(callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
                                   client_id=self.client_id, protocol=mqtt.MQTTv311,
                                   reconnect_on_failure=False)
        return MQTTConnection(self, client, uid).run(certification)

    def run(self):
        cfg = self.config
        token = uid = certification = None
        retry = Backoff(cfg)
        reconnect_reason = None
        while not self.stop_event.is_set():
            stage = "internal"
            try:
                # Age limits reuse on a new connection only. Never churn a live socket.
                ttl = cfg.mqtt_credential_ttl_seconds
                if certification is not None and ttl and self.monotonic() - self.last_cert >= ttl:
                    certification = None
                if token is None:
                    stage = "login"
                    self._begin(stage, "login_attempts")
                    token, uid = self.api.login()
                    self._login_status(True)
                    LOG.info("App login succeeded")
                if self.stop_event.is_set():
                    break
                if certification is None:
                    stage = "certification"
                    self._begin(stage, "cert_refreshes")
                    certification = self.api.certification(token, uid)
                    self.last_cert = self.monotonic()
                    # A denial applies only to the credentials used for that subscription.
                    for device in self.members():
                        device.rejected_until = 0
                    LOG.info("MQTT credentials obtained")
                if self.stop_event.is_set():
                    break
                stage = "mqtt"
                self._begin("connecting", "connection_attempts", reconnect_reason)
                result = self._session(uid, certification)
                if self.stop_event.is_set():
                    break
                self.finish(result)
                reconnect_reason = result.failure
                if result.stable:
                    retry.reset()
                if result.auth:
                    certification = None
                    wait = max(0, cfg.auth_retry_seconds - (self.monotonic() - self.last_cert))
                    LOG.warning("MQTT authorization rejected refresh_delay_seconds=%.0f", wait)
                else:
                    wait = retry.next_delay()
                    LOG.warning("MQTT ended reason=%s retry_seconds=%.1f", result.failure, wait)
            except CloudError as exc:
                if self.stop_event.is_set():
                    break
                if exc.auth:
                    token = uid = certification = self.client_id = None
                    self._login_status(False)
                self.finish(SessionResult(f"{stage}_failed", auth=exc.auth))
                LOG.warning("Cloud request failed stage=%s code=%s", exc.stage, exc.code)
                wait = cfg.auth_retry_seconds if exc.auth or exc.code == "http_429" else retry.next_delay()
            except Exception:
                # Exceptions may include broker details, request URLs or passwords.
                if self.stop_event.is_set():
                    break
                failure = f"{stage}_failed" if stage in ("login", "certification") else "internal_error"
                if stage == "mqtt":
                    reconnect_reason = failure
                self.finish(SessionResult(failure))
                LOG.error("Account worker failure stage=%s", stage)
                wait = retry.next_delay()
            self.stop_event.wait(wait)
