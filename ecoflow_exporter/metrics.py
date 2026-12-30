"""Prometheus metrics for received EcoFlow telemetry.

Only fresh, non-cached readings supplied by the collector are exposed as device
values. The per-metric availability and receive-age series remain useful when a
device value disappears. This module never logs or labels account credentials.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from prometheus_client import CollectorRegistry, generate_latest
from prometheus_client.core import CounterMetricFamily, GaugeMetricFamily

from .device_models import safe_device_labels
from .measurements import EXTRA_READINGS
from .recovery import (
    AC_FLAG_KEYS, AC_INPUT_KEYS, AC_OUTPUT_ENERGY_KEY, AC_OUTPUT_KEYS, SOC_KEYS,
    finite_number as _number, valid_energy_wh, valid_flag, valid_soc,
)


def _output_power(value) -> float | None:
    number = _number(value)
    return abs(number) if number is not None else None


@dataclass(frozen=True)
class MetricSpec:
    name: str
    help: str
    sources: tuple[str, ...]
    normalize: Callable = _number


# The most recently received valid candidate wins, rather than a fixed CMS/BMS
# preference hiding a fresh heartbeat behind an old display-property value.
SOC = MetricSpec("battery_soc_percent", "Battery state of charge in percent.", SOC_KEYS, valid_soc)
AC_FLAG = MetricSpec("ac_connected", "Native AC charger connection flag, 1 connected or 0 disconnected; verify on the device.",
                     AC_FLAG_KEYS, valid_flag)
DEVICE_METRICS = (
    SOC,
    MetricSpec("ac_input_power_watts", "AC input power in watts.", AC_INPUT_KEYS),
    MetricSpec("ac_output_power_watts", "Absolute AC output power in watts.",
               AC_OUTPUT_KEYS, _output_power),
    MetricSpec("ac_output_energy_wh", "Device-reported cumulative AC output energy in watt-hours.",
               (AC_OUTPUT_ENERGY_KEY,), valid_energy_wh),
    MetricSpec("total_input_power_watts", "Total input power in watts.", ("pow_in_sum_w",)),
    MetricSpec("total_output_power_watts", "Absolute total output power in watts.",
               ("pow_out_sum_w",), _output_power),
    MetricSpec("solar_input_power_watts", "Solar input power in watts.", ("pow_get_pv",)),
    AC_FLAG,
) + tuple(MetricSpec(spec.name, spec.help, (spec.name,)) for spec in EXTRA_READINGS)


def _selected(values: dict, spec: MetricSpec, now: float) -> tuple[float, float, float] | None:
    candidates = []
    for source in spec.sources:
        item = values.get(source)
        if not isinstance(item, dict):
            continue
        value = spec.normalize(item.get("value"))
        timestamp = _number(item.get("timestamp"))
        if value is None or timestamp is None or timestamp < 0:
            continue
        # A receipt timestamp materially ahead of the local wall clock is not
        # evidence of a fresh reading; do not turn it into a negative age.
        if timestamp > now:
            continue
        candidates.append((value, timestamp, max(0.0, now - timestamp)))
    return max(candidates, key=lambda entry: entry[1]) if candidates else None


MQTT_FAILURES = ("connect_failed", "connect_rejected", "connect_timeout", "subscription_failed",
                 "subscription_rejected", "subscription_timeout", "disconnected", "internal_error")
FAILURES = ("login_failed", "certification_failed", *MQTT_FAILURES)
PHASES = ("starting", "login", "certification", "connecting", "subscribing", *FAILURES)


def core_reading(values: dict, now: float, stale: float) -> tuple[str, float | None]:
    """Evaluate the same SOC and AC candidates used by the individual gauges."""
    readings = [_selected(values, spec, now) for spec in (SOC, AC_FLAG)]
    if any(item is not None and item[2] > stale for item in readings):
        return "stale_data", None
    if None in readings:
        return "incomplete_data", None
    return "ready", max(item[1] for item in readings)


def collection_state(snapshot: dict) -> str:
    if snapshot.get("connected") is not True or snapshot.get("subscribed") is not True:
        phase = snapshot.get("phase")
        return phase if phase in PHASES else "starting"
    if snapshot.get("can_read") is False:
        info = safe_device_labels(snapshot.get("device_info"))
        return "model_conflict" if info["identification"] == "conflict" else "unsupported_model"
    values = snapshot.get("values") or {}
    now = _number(snapshot.get("now")) or 0.0
    stale = _number(snapshot.get("stale_seconds"))
    if stale is None or stale <= 0:
        stale = 120.0
    if not values:
        since = _number(snapshot.get("subscribed_at"))
        return "no_data" if since is not None and now - since > stale else "waiting_data"
    state, _ = core_reading(values, now, stale)
    return state


def snapshot_ready(snapshot: dict) -> bool:
    return collection_state(snapshot) == "ready"


def _gauge(name: str, help_text: str, labels: list[str], value: float, *, extra_labels=None):
    family = GaugeMetricFamily(name, help_text, labels=["device", *(extra_labels or [])])
    family.add_metric(labels, value)
    return family


def _counter_value(value) -> float:
    number = _number(value)
    return number if number is not None and number >= 0 else 0


def _diagnostics(snapshot, device, now):
    # All label values other than the existing device alias are local constants.
    info = safe_device_labels(snapshot.get("device_info"))
    yield _gauge("ecoflow_device_info", "Inferred model and identification source, independent of connectivity.",
                 [device, info["model"], info["series"], info["identification"]], 1,
                 extra_labels=["model", "series", "identification"])
    yield _gauge("ecoflow_collection_state", "Current collection phase or telemetry state.",
                 [device, collection_state(snapshot)], 1, extra_labels=["state"])
    yield _gauge("ecoflow_consecutive_failures", "Background failures since fresh core telemetry was received.",
                 [device], _counter_value(snapshot.get("consecutive_failures")))
    last_success = _number(snapshot.get("last_success_timestamp"))
    if last_success is not None and 0 <= last_success <= now:
        yield _gauge("ecoflow_last_success_timestamp_seconds",
                     "Unix receipt time of the latest valid core update with fresh SOC and AC flag.",
                     [device], last_success)
    failure = snapshot.get("last_failure")
    timestamp = _number(snapshot.get("last_failure_timestamp"))
    if failure in FAILURES and timestamp is not None and 0 <= timestamp <= now:
        yield _gauge("ecoflow_last_failure_timestamp_seconds", "Unix time of the last background failure.",
                     [device, failure], timestamp, extra_labels=["reason"])
    rejections = GaugeMetricFamily("ecoflow_mqtt_last_rejection_code",
                                   "MQTT reason codes from the last rejected connection or subscription.",
                                   labels=["device", "operation"])
    for operation in ("connect", "property", "get_reply"):
        code = snapshot.get("rejections", {}).get(operation)
        if isinstance(code, int) and 128 <= code <= 255:
            rejections.add_metric([device, operation], code)
    if rejections.samples:
        yield rejections
    reconnects = CounterMetricFamily("ecoflow_mqtt_reconnects_by_reason",
                                     "MQTT reconnect attempts by cause of the preceding MQTT session end.",
                                     labels=["device", "reason"])
    for reason in MQTT_FAILURES:
        reconnects.add_metric([device, reason], _counter_value(snapshot.get("reconnects_by_reason", {}).get(reason)))
    yield reconnects


class _EcoFlowCollector:
    def __init__(self, snapshot: dict):
        self.snapshot = snapshot

    def collect(self):
        snapshot = self.snapshot
        device = str(snapshot.get("device") or "river3")
        now = _number(snapshot.get("now"))
        if now is None:
            now = 0.0
        stale = _number(snapshot.get("stale_seconds"))
        if stale is None or stale <= 0:
            stale = 120.0
        connected = snapshot.get("connected") is True
        subscribed = snapshot.get("subscribed") is True
        ready_transport = connected and subscribed and snapshot.get("can_read") is not False
        labels = [device]

        probe_success = snapshot.get("probe_success")
        if isinstance(probe_success, bool):
            yield _gauge("probe_success", "Whether fresh core telemetry is available for this probe.",
                         labels, int(probe_success))
        yield _gauge("ecoflow_mqtt_connected", "Whether the MQTT connection is established.", labels, int(connected))
        yield _gauge("ecoflow_mqtt_subscribed", "Whether the device subscriptions are acknowledged.", labels, int(subscribed))
        yield _gauge("ecoflow_login_success", "Whether the most recent account login succeeded.", labels,
                     int(snapshot.get("login_ok") is True))
        yield from _diagnostics(snapshot, device, now)

        values = snapshot.get("values")
        if not isinstance(values, dict):
            values = {}
        available = GaugeMetricFamily(
            "ecoflow_metric_available",
            "Whether this device metric has a valid fresh reading and an active MQTT subscription.",
            labels=["device", "metric"],
        )
        ages = GaugeMetricFamily(
            "ecoflow_metric_age_seconds", "Seconds since the selected device field was last received, including stale fields.",
            labels=["device", "metric"],
        )
        received = GaugeMetricFamily(
            "ecoflow_metric_last_received_timestamp_seconds", "Unix time when the selected device field was received.",
            labels=["device", "metric"],
        )
        any_available = False
        for spec in DEVICE_METRICS:
            selection = _selected(values, spec, now)
            current = bool(ready_transport and selection is not None and selection[2] <= stale)
            available.add_metric([device, spec.name], int(current))
            family = GaugeMetricFamily("ecoflow_" + spec.name, spec.help, labels=["device"])
            if selection is not None:
                value, timestamp, age = selection
                ages.add_metric([device, spec.name], age)
                received.add_metric([device, spec.name], timestamp)
                if current:
                    family.add_metric(labels, value)
                    any_available = True
            yield family
        yield available
        yield ages
        yield received
        yield _gauge("ecoflow_telemetry_available", "Whether at least one supported device metric is fresh and available.",
                     labels, int(any_available))

        # These describe past observations, independent of current telemetry availability.
        for key, name, help_text in (
            ("ac_last_outage", "ecoflow_ac_last_outage_timestamp_seconds",
             "Unix receipt time of the last observed AC disconnection."),
            ("ac_last_restore", "ecoflow_ac_last_restore_timestamp_seconds",
             "Unix receipt time of the last observed AC reconnection."),
            ("ac_last_duration", "ecoflow_ac_last_outage_duration_seconds",
             "Elapsed seconds of the latest AC interruption, only when both edges were observed continuously."),
        ):
            recorded = _number(snapshot.get(key))
            if recorded is not None and recorded >= 0:
                yield _gauge(name, help_text, labels, recorded)

        last_live = _number(snapshot.get("last_live_timestamp"))
        if last_live is not None and 0 <= last_live <= now + 5:
            yield _gauge("ecoflow_last_live_received_timestamp_seconds", "Unix time of the last decoded non-cached device message.",
                         labels, last_live)
            yield _gauge("ecoflow_last_live_receive_age_seconds", "Seconds since the last decoded non-cached device message.",
                         labels, max(0.0, now - last_live))
        last_read = _number(snapshot.get("last_read_timestamp"))
        if last_read is not None and 0 <= last_read <= now + 5:
            yield _gauge("ecoflow_last_read_timestamp_seconds", "Unix time of the last read request attempt.", labels, last_read)
        reason = snapshot.get("last_read_reason")
        if reason in {"no_data", "stale_data"}:
            yield _gauge("ecoflow_last_read_reason", "Reason for the latest read request attempt.",
                         [device, reason], 1, extra_labels=["reason"])

        counters = snapshot.get("counters")
        if not isinstance(counters, dict):
            counters = {}
        definitions = (
            ("ecoflow_ac_outages", "Observed AC connected-to-disconnected transitions in this session.", "ac_outages"),
            ("ecoflow_ac_restores", "Observed AC disconnected-to-connected transitions in this session.", "ac_restores"),
            ("ecoflow_mqtt_messages", "MQTT messages received for the configured device.", "messages"),
            ("ecoflow_live_messages", "Decoded non-cached messages containing device fields.", "decoded_live"),
            ("ecoflow_cached_messages", "Cached or reply messages received for the configured device.", "cached"),
            ("ecoflow_decode_errors", "Messages that failed telemetry decoding.", "decode_errors"),
            ("ecoflow_mqtt_reconnects", "MQTT reconnect attempts after the initial connection.", "reconnects"),
            ("ecoflow_auth_errors", "Account or MQTT authentication failures.", "auth_errors"),
            ("ecoflow_read_errors", "Read request attempts that failed to enter the local MQTT publish queue.", "read_errors"),
            ("ecoflow_login_attempts", "EcoFlow account login attempts.", "login_attempts"),
            ("ecoflow_certificate_refreshes", "MQTT certification refresh attempts.", "cert_refreshes"),
            ("ecoflow_mqtt_connection_attempts", "MQTT connection attempts, including the initial connection.", "connection_attempts"),
        )
        for name, help_text, key in definitions:
            family = CounterMetricFamily(name, help_text, labels=["device"])
            family.add_metric(labels, _counter_value(counters.get(key, 0)))
            yield family
        reads = CounterMetricFamily("ecoflow_read_requests", "Read request attempts by trigger reason.", labels=["device", "reason"])
        reads.add_metric([device, "no_data"], _counter_value(counters.get("reads_no_data", 0)))
        reads.add_metric([device, "stale_data"], _counter_value(counters.get("reads_stale", 0)))
        yield reads


def render_metrics(snapshot: dict) -> bytes:
    """Return Prometheus text exposition with a registry scoped to this scrape.

    ``values`` must contain only genuine non-cached live telemetry. Its timestamps
    are local receipt times, not unverified device-provided timestamps.
    """
    registry = CollectorRegistry(auto_describe=False)
    registry.register(_EcoFlowCollector(snapshot))
    return generate_latest(registry)


__all__ = ["DEVICE_METRICS", "collection_state", "core_reading", "render_metrics", "snapshot_ready"]
