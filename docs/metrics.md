# Metrics reference

**English** · [简体中文](metrics.zh-CN.md) · [繁體中文](metrics.zh-TW.md) · [Home](../README.md)

This reference covers **v0.8.0**. Use `up` to check the scrape, `probe_success` to check the device and `ecoflow_metric_available` to check one reading. For failed checks, see [Troubleshooting](troubleshooting.md).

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

## Optional readings on `/probe`

Version v0.8.0 adds **50 optional gauges** to the 8 existing device readings, for up to 58 readings per device. The [field mapping](../ecoflow_exporter/measurements.py) accepts each new value only from its listed live Protobuf report. Other commands and JSON fields with similar names cannot supply these values. A device may report only some of them.

Each reading has its own availability, age and receipt time. A missing or invalid field leaves its last valid value and timestamp unchanged. Once that value expires, the exporter omits it and reports availability 0. An explicit zero remains valid. Check only the fields your alerts require. For example, query battery temperature availability per device.

```promql
ecoflow_metric_available{job="ecoflow",metric="battery_temperature_celsius"}
```

These readings can set `ecoflow_telemetry_available` to 1. They never trigger additional reads, determine `probe_success` or update `ecoflow_last_success_timestamp_seconds` on their own. Only the native AC connection flag establishes AC status.

### BMS heartbeat `32/50` (26 readings)

The exporter divides mV, mA and mAh by 1,000 to report V, A and Ah. Ampere-hours measure charge. Use the separate Wh reading for AC output energy. The BMS supplies the SOH estimates, cycle count and cumulative charge readings. Their calculation and reset conditions remain unverified. The exporter reports the raw fault, alarm and protection states without interpreting their codes.

| Metric | Protobuf field | Unit and meaning |
|---|---|---|
| `ecoflow_battery_voltage_volts` | `vol` | Pack voltage (V) |
| `ecoflow_battery_current_amperes` | `amp` | Pack current (A), with the reported sign |
| `ecoflow_battery_temperature_celsius` | `temp` | Battery temperature (°C) |
| `ecoflow_battery_cycles` | `cycles` | Reported cycle count |
| `ecoflow_battery_soh_percent` | `soh` | Battery state of health (SOH, %) |
| `ecoflow_battery_real_soh_percent` | `real_soh` | Reported real SOH estimate (%) |
| `ecoflow_battery_cycle_soh_percent` | `cycle_soh` | Reported cycle SOH estimate (%) |
| `ecoflow_battery_design_capacity_ah` | `design_cap` | Design capacity (Ah) |
| `ecoflow_battery_full_capacity_ah` | `full_cap` | Full charge capacity (Ah) |
| `ecoflow_battery_remaining_capacity_ah` | `remain_cap` | Remaining capacity (Ah) |
| `ecoflow_battery_charged_ah` | `accu_chg_cap` | Cumulative charge (Ah) |
| `ecoflow_battery_discharged_ah` | `accu_dsg_cap` | Cumulative discharge (Ah) |
| `ecoflow_battery_input_power_watts` | `input_watts` | Battery input power (W) |
| `ecoflow_battery_output_power_watts` | `output_watts` | Battery output power (W) |
| `ecoflow_battery_cells_in_series` | `cell_series_num` | Number of cells in series |
| `ecoflow_battery_cell_min_voltage_volts` | `min_cell_vol` | Lowest cell voltage (V) |
| `ecoflow_battery_cell_max_voltage_volts` | `max_cell_vol` | Highest cell voltage (V) |
| `ecoflow_battery_cell_voltage_difference_volts` | `max_vol_diff` | Reported cell voltage spread (V) |
| `ecoflow_battery_cell_min_temperature_celsius` | `min_cell_temp` | Lowest cell temperature (°C) |
| `ecoflow_battery_cell_max_temperature_celsius` | `max_cell_temp` | Highest cell temperature (°C) |
| `ecoflow_battery_balance_state` | `balance_state` | Cell balancing state code |
| `ecoflow_battery_fault_code` | `bms_fault` | BMS fault code |
| `ecoflow_battery_alarm_state_1` | `bms_alarm_state1` | BMS alarm state 1 |
| `ecoflow_battery_alarm_state_2` | `bms_alarm_state2` | BMS alarm state 2 |
| `ecoflow_battery_protection_state_1` | `bms_protect_state1` | BMS protection state 1 |
| `ecoflow_battery_protection_state_2` | `bms_protect_state2` | BMS protection state 2 |

### Display report `254/21` (21 readings)

Settings are read-only. For switches, 1 means enabled and 0 disabled. The UPS alarm flag and component error codes retain their reported values.

| Metric | Protobuf field | Unit and meaning |
|---|---|---|
| `ecoflow_battery_charge_limit_percent` | `cms_max_chg_soc` | Upper charging limit (% SOC) |
| `ecoflow_battery_discharge_limit_percent` | `cms_min_dsg_soc` | Lower discharging limit (% SOC) |
| `ecoflow_battery_charge_state` | `bms_chg_dsg_state` | Battery state. 0 idle, 1 discharging, 2 charging |
| `ecoflow_ac_output_frequency_hertz` | `ac_out_freq` | AC output frequency (Hz) |
| `ecoflow_ac_charging_limit_watts` | `plug_in_info_ac_in_chg_pow_max` | AC charging power limit (W) |
| `ecoflow_usb_a1_output_power_watts` | `pow_get_qcusb1` | USB-A 1 output power, absolute value (W) |
| `ecoflow_usb_a2_output_power_watts` | `pow_get_qcusb2` | USB-A 2 output power, absolute value (W) |
| `ecoflow_usb_c1_output_power_watts` | `pow_get_typec1` | USB-C 1 output power, absolute value (W) |
| `ecoflow_usb_c2_output_power_watts` | `pow_get_typec2` | USB-C 2 output power, absolute value (W) |
| `ecoflow_dc_12v_output_power_watts` | `pow_get_12v` | 12 V DC output power, absolute value (W) |
| `ecoflow_solar_input_connected` | `plug_in_info_pv_flag` | PV input connection flag (0/1) |
| `ecoflow_solar_input_current_limit_amperes` | `plug_in_info_pv_dc_amp_max` | PV input current limit (A) |
| `ecoflow_backup_reserve_enabled` | `energy_backup_en` | Backup reserve enabled (0/1) |
| `ecoflow_backup_reserve_percent` | `energy_backup_start_soc` | Backup reserve threshold (% SOC) |
| `ecoflow_ac_always_on_enabled` | `ac_always_on_flag` | AC always-on setting (0/1) |
| `ecoflow_xboost_enabled` | `xboost_en` | X-Boost enabled (0/1) |
| `ecoflow_ups_alarm` | `ups_alram` | Native UPS alarm flag (0/1) |
| `ecoflow_bms_error_code` | `bms_err_code` | BMS error code reported by the display |
| `ecoflow_pd_error_code` | `pd_err_code` | PD error code |
| `ecoflow_mppt_error_code` | `mppt_err_code` | MPPT error code |
| `ecoflow_inverter_error_code` | `llc_inv_err_code` | Inverter error code |

### Runtime report `254/22` (3 readings)

In a [three-device test](development/validation.md), only the R651 sent these readings. Its runtime report indicated a 300-second interval. With the default 120-second freshness limit, these three readings can disappear between reports even while `probe_success=1`. The exporter waits for the next valid report and never substitutes the nominal output voltage.

| Metric | Protobuf field | Unit and meaning |
|---|---|---|
| `ecoflow_ac_output_voltage_volts` | `plug_in_info_ac_out_vol` | Reported AC output voltage (V) |
| `ecoflow_pcs_ac_temperature_celsius` | `temp_pcs_ac` | PCS AC temperature (°C) |
| `ecoflow_pcs_dc_temperature_celsius` | `temp_pcs_dc` | PCS DC temperature (°C) |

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
