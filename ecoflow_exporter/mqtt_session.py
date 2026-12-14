"""One MQTT connection attempt, with a separate subscription per device."""
from __future__ import annotations

from dataclasses import dataclass, field
import logging
import random
import ssl
from typing import TYPE_CHECKING

import paho.mqtt.client as mqtt

from .cloud import transport_error_code
from .config import MAX_DEVICE_SESSIONS, Config

if TYPE_CHECKING:
    from .account import AccountSession
    from .collector import Collector

LOG = logging.getLogger("ecoflow_exporter")
ACK_TIMEOUT = 30
STABLE_SECONDS = 60
TICK_SECONDS = 0.5


class Backoff:
    """Exponential retry with jitter bounded by the configured limits."""

    def __init__(self, config: Config):
        self.minimum = config.reconnect_min_seconds
        self.maximum = config.reconnect_max_seconds
        self.reset()

    def reset(self):
        self.delay = self.minimum

    def next_delay(self):
        base = self.delay
        self.delay = min(base * 2, self.maximum)
        return random.uniform(max(self.minimum, base * 0.8), min(self.maximum, base * 1.2))


@dataclass
class SessionResult:
    failure: str = "connect_failed"
    auth: bool = False
    stable: bool = False
    rejections: dict[str, int] | None = None
    recorded: bool = field(default=False, init=False, compare=False, repr=False)


class _Subscription:
    def __init__(self, device: Collector, uid: str):
        self.device = device
        sn = device.config.sn
        self.topics = (f"/app/device/property/{sn}", device.get_topic(uid) + "_reply")
        self.mid = None
        self.deadline = device.rejected_until
        self.retry = Backoff(device.config)
        self.rejected = False
        self.accept_early = True
        self.requested = False
        self.read = None

    def failed(self, now, failure, rejections=None):
        self.mid = None
        self.accept_early = False
        self.rejected = bool(rejections)
        delay = self.device.config.auth_retry_seconds if self.rejected else self.retry.next_delay()
        self.deadline = now + delay
        if self.rejected:
            self.device.rejected_until = self.deadline
        self.device.subscription_failed(failure, rejections)
        LOG.warning("Device subscription failed reason=%s retry_seconds=%.1f", failure, delay)


class MQTTConnection:
    """Drive Paho on the account worker so MID registration precedes every SUBACK."""

    def __init__(self, account: AccountSession, client, uid: str):
        self.account, self.client, self.uid = account, client, uid
        self.now = account.monotonic
        self.result = SessionResult()
        self.subscriptions: dict[Collector, _Subscription] = {}
        self.pending: dict[int, _Subscription] = {}
        self.removing: dict[int, str] = {}
        self.unsubscribe_failed = False
        self.routes: dict[str, _Subscription] = {}
        self.established_at = None

    def _finish(self, failure=None, *, auth=False, rejections=None):
        with self.account.lock:
            if self.result.recorded:
                return
            # Recheck membership under lock. A new device may have joined since
            # the last tick, and must get a chance to subscribe on this socket.
            if failure in (None, "subscription_rejected"):
                if (self.subscriptions and all(sub.rejected for sub in self.subscriptions.values())
                        and self.subscriptions.keys() == set(self.account.devices.values())):
                    failure, auth = "subscription_rejected", True
                elif failure == "subscription_rejected":
                    return
            if failure:
                self.result.failure = failure
            self.result.auth = auth
            self.result.rejections = rejections
            if self.established_at is not None:
                self.result.stable = self.now() - self.established_at >= STABLE_SECONDS
            self.account.finish(self.result)

    def _subscribe(self, sub, now):
        sub.rejected = False
        with sub.device.lock:
            if sub.device.stop_event.is_set():
                return
            sub.device.phase = "subscribing"
        try:
            rc, mid = self.client.subscribe([(topic, 1) for topic in sub.topics])
        except Exception:
            rc = mqtt.MQTT_ERR_UNKNOWN
        if self.result.recorded:
            return
        if rc != mqtt.MQTT_ERR_SUCCESS or mid is None or mid in self.pending:
            sub.failed(now, "subscription_failed")
            return
        self.pending[mid] = sub
        sub.requested = True
        sub.mid, sub.deadline = mid, now + ACK_TIMEOUT

    def _remove(self, sub):
        self.subscriptions.pop(sub.device)
        self.pending.pop(sub.mid, None)
        for topic in sub.topics:
            self.routes.pop(topic, None)
        if not sub.requested:
            return
        # Even if UNSUBSCRIBE cannot be queued, no in-flight message can reach
        # the retired collector. The next MQTT connection starts clean.
        try:
            rc, mid = self.client.unsubscribe(list(sub.topics))
        except Exception:
            rc = mqtt.MQTT_ERR_UNKNOWN
        if rc == mqtt.MQTT_ERR_SUCCESS:
            self.removing[mid] = sub.topics[0]
        else:
            # No UNSUBACK will follow. Gate re-attachments on a fresh SUBACK.
            self.unsubscribe_failed = True
            LOG.warning("Device unsubscribe enqueue failed")

    def _sync(self, now):
        members = self.account.members()
        # Retire old generations before installing a new lease for the same SN.
        for device in self.subscriptions.keys() - set(members):
            self._remove(self.subscriptions[device])
        if not any(device.subscribed for device in members):
            self.established_at = None
        for device in members:
            if self.result.recorded:
                return
            if device not in self.subscriptions and not device.stop_event.is_set():
                sub = _Subscription(device, self.uid)
                self.subscriptions[device] = sub
                for topic in sub.topics:
                    self.routes[topic] = sub
                if self.unsubscribe_failed or sub.topics[0] in self.removing.values():
                    sub.accept_early = False
                if sub.deadline > now:
                    sub.rejected = True
                    with device.lock:
                        device.phase = "subscription_rejected"
                else:
                    self._subscribe(sub, now)

    def _tick(self, now):
        self._sync(now)
        # A lone denial must not block a later joiner during auth cooldown.
        # Keep the socket open and recheck the entire membership before refresh.
        if (self.subscriptions and all(sub.rejected for sub in self.subscriptions.values())
                and self.account.last_cert is not None
                and now - self.account.last_cert >= self.account.config.auth_retry_seconds):
            self._finish("subscription_rejected")
            return
        for sub in self.subscriptions.values():
            device = sub.device
            if self.result.recorded or device.stop_event.is_set():
                continue
            if device.subscribed:
                # One outstanding QoS 1 read per device. Never wait for an ACK
                # here: another target may already need its own recovery.
                if sub.read is None or sub.read.is_published():
                    sub.read = device.recover(self.client, self.uid, now)
            elif now >= sub.deadline:
                if sub.mid is not None:
                    self.pending.pop(sub.mid)
                    sub.failed(now, "subscription_timeout")
                else:
                    self._subscribe(sub, now)

    def on_connect(self, client, userdata, flags, reason, properties):
        if self.result.recorded:
            return
        if reason.is_failure:
            self._finish("connect_rejected", auth=reason.value in {134, 135}, rejections={"connect": reason.value})
            LOG.warning("MQTT connection rejected code=%d", reason.value)
            return
        self.account.broker_connected()
        self.result.failure = "subscription_failed"
        self._sync(self.now())

    def on_subscribe(self, client, userdata, mid, reasons, properties):
        sub = self.pending.pop(mid, None)
        if self.result.recorded or sub is None:
            return
        sub.mid = None
        if sub.device.stop_event.is_set():
            return
        now = self.now()
        if now >= sub.deadline:
            sub.failed(now, "subscription_timeout")
            return
        if not reasons or len(reasons) != len(sub.topics):
            sub.failed(now, "subscription_failed")
            return
        rejected = {}
        for operation, reason in zip(("property", "get_reply"), reasons, strict=True):
            if reason.is_failure:
                rejected[operation] = reason.value
                LOG.warning("Cloud subscription rejected operation=%s code=%d", operation, reason.value)
        if rejected:
            sub.failed(now, "subscription_rejected", rejected)
            return
        sub.retry.reset()
        sub.device.subscription_ready()
        if self.established_at is None:
            self.established_at = now
        self.result.failure = "disconnected"
        LOG.info("Cloud subscription ready")

    def on_unsubscribe(self, client, userdata, mid, reasons, properties):
        self.removing.pop(mid, None)

    def on_message(self, client, userdata, message):
        try:
            topic = message.topic
        except UnicodeDecodeError:
            return
        sub = self.routes.get(topic)
        if self.result.recorded or sub is None or sub.device.stop_event.is_set():
            return
        # Allow early property packets only during an active subscription attempt.
        if (sub.mid is not None and sub.accept_early) or sub.device.subscribed:
            sub.device.receive(message.payload, retained=message.retain, reply=topic == sub.topics[1])

    def on_disconnect(self, client, userdata, flags, reason, properties):
        self._finish()

    def run(self, certification):
        host, port, username, password = certification
        client, stopped = self.client, self.account.stop_event
        client.username_pw_set(username, password)
        # Paho normally queues after 20 unacknowledged publishes. Bound the
        # queue and send immediately even at the largest supported pool size.
        client.max_inflight_messages_set(MAX_DEVICE_SESSIONS)
        client.max_queued_messages_set(MAX_DEVICE_SESSIONS)
        client.tls_set_context(ssl.create_default_context())
        client.connect_timeout = 20
        client.on_connect, client.on_subscribe = self.on_connect, self.on_subscribe
        client.on_disconnect, client.on_message = self.on_disconnect, self.on_message
        client.on_unsubscribe = self.on_unsubscribe
        try:
            if stopped.is_set():
                return self.result
            client.connect(host, port, keepalive=30)
            deadline = self.now() + ACK_TIMEOUT
            next_tick = 0
            while not stopped.is_set() and not self.result.recorded:
                rc = client.loop(timeout=TICK_SECONDS)
                if rc != mqtt.MQTT_ERR_SUCCESS or stopped.is_set() or self.result.recorded:
                    break
                now = self.now()
                if self.account.connected and now >= next_tick:
                    self._tick(now)
                    next_tick = now + TICK_SECONDS
                elif not self.account.connected and now >= deadline:
                    self._finish("connect_timeout")
        except (OSError, ValueError) as exc:
            if self.result.failure == "connect_failed" and isinstance(exc, TimeoutError):
                self._finish("connect_timeout")
            LOG.warning("MQTT transport failed code=%s", transport_error_code(exc))
        except Exception:
            self._finish("internal_error")
            LOG.error("MQTT processing failed")
        finally:
            self._finish()
            try:
                client.disconnect()
            except Exception:
                pass
            # Release the bound callback cycle and Paho's wakeup sockets now.
            client.on_connect = client.on_subscribe = client.on_unsubscribe = None
            client.on_disconnect = client.on_message = None
        return self.result
