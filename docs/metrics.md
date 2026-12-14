# Metrics reference

**English** · [简体中文](metrics.zh-CN.md) · [繁體中文](metrics.zh-TW.md) · [Home](../README.md)

This reference covers **v0.6.0**. Use `up` to check the scrape, `probe_success` to check the device and `ecoflow_metric_available` to check one reading. For failed checks, see [Troubleshooting](troubleshooting.md).

## Endpoints and labels

| GET path | What a 200 response tells you |
|---|---|
| `/probe` | The exporter accepted a request for one device. Cloud login and telemetry may still be pending or failed. Use the device job with Basic Auth. |
| `/metrics` | Build and session pool statistics are available. Scrape separately without device credentials. This endpoint never starts a login. |
| `/healthz` | The service is running. Docker checks this endpoint. |
| `/readyz` | At least one device session is ready. Other devices may still lack readings. |
| `/` | Lists the available paths. |

Every `/probe` sample carries `device`, the alias from `device_name` (default `river3`). The [scraper](configuration.md) supplies `job`, `instance` and `sn` and generates `up`. The raw response omits the SN. Use a unique alias for each target. The queries below assume `job="ecoflow"`.

Names ending in `_total` are counters. Other exporter metrics are gauges. Timestamps use Unix seconds on the exporter host and reflect local observations. Device sampling times may differ.

## Device identification on `/probe`

Each `/probe` response includes one `ecoflow_device_info` gauge with a value of 1, even before login. Read `model` and `series` for the inferred device and `identification` for the source of that inference. Possible sources are `sn_prefix`, `product_id`, `sn_and_product_id`, `unknown` and `conflict`.

```promql
ecoflow_device_info{job="ecoflow"}
```

Check [device support](devices.md) if the model appears but readings are missing. After subscription, `unsupported_model` and `model_conflict` both suppress physical readings and on-demand GETs and keep `probe_success=0`. **v0.4.0** lacks this metric and both model states. See the [upgrade guide](migration.md).

## Device readings on `/probe`

| Metric | Unit and meaning |
|---|---|
| `ecoflow_battery_soc_percent` | Battery state of charge (SOC), 0–100%. |
| `ecoflow_ac_connected` | Native AC charger flag. 1 means connected, 0 disconnected. Validate it against mains power on your device. |
| `ecoflow_ac_input_power_watts` | Instantaneous AC input in W. |
| `ecoflow_ac_output_power_watts` | Absolute AC output power in W. |
| `ecoflow_ac_output_energy_wh` | Cumulative energy supplied to AC loads in Wh, as reported by the device. |
| `ecoflow_total_input_power_watts` | Total input power in W. |
| `ecoflow_total_output_power_watts` | Absolute total output power in W. |
| `ecoflow_solar_input_power_watts` | Solar input power in W. |

### Common checks

| Query | Interpretation |
|---|---|
| `ecoflow_battery_soc_percent{job="ecoflow",sn="YOUR_DEVICE_SN"}` | Battery charge of a specific device. Replace the placeholder locally. |
| `ecoflow_battery_soc_percent{job="ecoflow"} < 30` | Low battery. The [example rules](../examples/ALERTS.md) also check for readings below 10%. |
| `ecoflow_ac_connected{job="ecoflow"} == 0` | The device reports AC disconnected. |
| `ecoflow_metric_available{job="ecoflow",metric="ac_connected"} == 0` | The AC flag is unknown or stale. Alert on missing data separately. |

### Freshness

Each field ages from its last live report. At the default `ECOFLOW_STALE_SECONDS=120`, a reading remains valid at exactly 120 seconds. After that the sample disappears. A disconnect clears live readings. The exporter preserves explicit zeros and never fills gaps with zero. Retained messages, `get_reply`, cloud snapshots and repeated scrapes cannot refresh a field.

The `metric` label is the field name without `ecoflow_`, for example `ac_connected`.

| Metric | Meaning |
|---|---|
| `ecoflow_metric_available{metric="…"}` | 1 when the field is valid and fresh and the subscription is active, otherwise 0. |
| `ecoflow_metric_age_seconds{metric="…"}` | Seconds since receipt. May remain visible after expiry. |
| `ecoflow_metric_last_received_timestamp_seconds{metric="…"}` | Receipt time of the selected valid reading. Both time metrics are omitted without a valid reading. |
| `ecoflow_telemetry_available` | 1 if any reading is available. Even a single power reading qualifies. |

### AC output energy

[Tests on two R655 devices](development/validation.md) indicate about 1 Wh per step. The exporter follows the device reading even when it decreases. Its starting point and reset behavior are unknown. Do not apply `increase()` to this gauge or use it directly for period consumption, grid billing or UPS losses. An absent or stale energy reading never triggers a read or affects `probe_success`.

Use an instant query to display the latest reading in kWh. Check availability separately.

```promql
ecoflow_ac_output_energy_wh{job="ecoflow"} / 1000
```

```promql
ecoflow_metric_available{job="ecoflow",metric="ac_output_energy_wh"}
```

### AC events

| Metric | Meaning |
|---|---|
| `ecoflow_ac_outages_total` | Observed AC flag transitions from 1 to 0. |
| `ecoflow_ac_restores_total` | Observed transitions from 0 to 1. |
| `ecoflow_ac_last_outage_timestamp_seconds` | Receipt time of the latest disconnection. |
| `ecoflow_ac_last_restore_timestamp_seconds` | Receipt time of the latest restoration. |
| `ecoflow_ac_last_outage_duration_seconds` | Elapsed seconds for the last continuously observed pair, measured with a monotonic clock. A new disconnection clears the old duration. |

The first valid flag sets a baseline. Starting at 0 and moving to 1 counts one restoration with unknown duration. Repeated valid flags maintain continuity. A disconnect, invalid or expired flag, or clock rollback breaks the sequence. Never subtract the two latest timestamps to reconstruct a missing duration.

A continuous `1 → 0 → 1` between scrapes increments both counters. A transition the cloud never delivers cannot be counted. Use the following query with enough samples to detect recent interruptions.

```promql
increase(ecoflow_ac_outages_total{job="ecoflow"}[2m]) > 0
```

## Session diagnostics on `/probe`

Event history and diagnostic counters survive MQTT credential refreshes and reconnects in the same device session. A new device session starts with a fresh history after idle eviction, a change of account or password, or a process restart. Unscraped events can then be lost.

### Collection diagnostics

| Metric | Meaning |
|---|---|
| `probe_success` | 1 when connected and subscribed with fresh, valid SOC and AC flag. A disconnected AC input (flag 0) can still yield 1. |
| `ecoflow_collection_state{state="…"}` | One sample with value 1 for the current phase. See [states and actions](troubleshooting.md). |
| `ecoflow_login_success` | App login status, 1 for success. |
| `ecoflow_mqtt_connected` | 1 while the shared MQTT connection is up, even if this device’s subscriptions failed. |
| `ecoflow_mqtt_subscribed` | 1 once the broker accepts both subscriptions. |
| `ecoflow_last_success_timestamp_seconds` | Latest valid SOC or AC flag update with both fields fresh. Omitted before the first success. Power and energy updates alone cannot advance it. |
| `ecoflow_consecutive_failures` | Background failures since the last successful core readings. Staleness alone does not increment it. |
| `ecoflow_last_failure_timestamp_seconds{reason="…"}` | Latest background failure time and cause. Remains visible after recovery. |
| `ecoflow_mqtt_last_rejection_code{operation="…"}` | Codes from the latest rejection, only for rejected operations with a code. `connect` means connection, `property` live subscription and `get_reply` read-reply subscription. |

### Attempts, messages and reads

Each device counts the shared login, credential and MQTT connection attempts it observes while in the pool. A device joining an existing connection can be ready with zero attempts. Devices sharing the connection can count the same retry. **Do not sum these counters across devices.** Retrying a single device’s subscriptions does not increment the reconnect counters.

| Metric | What it counts |
|---|---|
| `ecoflow_login_attempts_total` | App login attempts. |
| `ecoflow_certificate_refreshes_total` | Requests for MQTT credentials, including the first. |
| `ecoflow_auth_errors_total` | Account or MQTT authentication and authorization failures. |
| `ecoflow_mqtt_connection_attempts_total` | All MQTT connection attempts. |
| `ecoflow_mqtt_reconnects_total` | Reconnect attempts, excluding the initial connection. |
| `ecoflow_mqtt_reconnects_by_reason_total{reason="…"}` | Reconnect attempts grouped by the previous MQTT failure. The sum equals `ecoflow_mqtt_reconnects_total`. |
| `ecoflow_mqtt_messages_total` | All MQTT messages received for the device. |
| `ecoflow_live_messages_total` | Decoded non-cached messages containing device fields. |
| `ecoflow_cached_messages_total` | Retained messages, cloud snapshots and read replies. |
| `ecoflow_decode_errors_total` | Decoding errors, including oversized or unrecognized messages. |
| `ecoflow_read_requests_total{reason="…"}` | Read attempts grouped by `no_data` or `stale_data`. |
| `ecoflow_read_errors_total` | Read attempts that failed to enter the local MQTT publish queue. |

The MQTT reconnect reasons are `connect_failed`, `connect_timeout`, `connect_rejected`, `subscription_failed`, `subscription_timeout`, `subscription_rejected`, `disconnected` and `internal_error`. The last failure can also report `login_failed` or `certification_failed`.

| Metric | Meaning |
|---|---|
| `ecoflow_last_live_received_timestamp_seconds` | Receipt time of the latest decoded live message with device fields. |
| `ecoflow_last_live_receive_age_seconds` | Seconds since that message. Individual readings may be older. |
| `ecoflow_last_read_timestamp_seconds` | Time of the latest read attempt. |
| `ecoflow_last_read_reason{reason="…"}` | 1 for the most recent trigger. Omitted before the first attempt, as is the timestamp. |

After subscription on a supported device, missing or invalid SOC or AC flag triggers a read for `no_data`. Expired SOC, AC flag or previously reported AC input or output power triggers `stale_data`. A fresh valid source satisfies its group. Power fields that have never appeared do not trigger reads. The exporter sends only on-demand read-only Protobuf GETs. Each attempt starts a cooldown (`ECOFLOW_READ_COOLDOWN_SECONDS`, default 30 seconds), even if local enqueue fails. The cooldown survives reconnection. While a GET awaits broker acknowledgement, only that device pauses further reads on this connection.

## Build and pool on `/metrics`

| Metric | Meaning |
|---|---|
| `ecoflow_exporter_build_info` | 1 with `version`, `revision` and `python_version`. Releases include the full commit SHA. Source runs and builds without `VCS_REF` usually show `revision="unknown"`. |
| `ecoflow_exporter_account_sessions` | Active account sessions, including those waiting to retry. |
| `ecoflow_exporter_mqtt_connections` | Account sessions currently connected to MQTT. |
| `ecoflow_exporter_sessions` | Number of device sessions currently in the pool. |
| `ecoflow_exporter_sessions_created_total` | Sessions created since process start. |
| `ecoflow_exporter_sessions_reused_total` | Requests that reused an existing session. |
| `ecoflow_exporter_sessions_evicted_total` | Idle sessions evicted. |
| `ecoflow_exporter_sessions_rejected_total` | Requests rejected because the pool was full. |

For two devices sharing one healthy connection on an otherwise idle exporter, expect `ecoflow_exporter_sessions=2`, `ecoflow_exporter_account_sessions=1` and `ecoflow_exporter_mqtt_connections=1`. The pool exports these totals without account or device labels. Check `ecoflow_mqtt_subscribed` on each `/probe` to confirm both subscriptions for that device.

Check for recent capacity problems with a separate `/metrics` scrape.

```promql
increase(ecoflow_exporter_sessions_rejected_total[5m]) > 0
```
