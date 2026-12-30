# Changelog

[Upgrade guide](docs/migration.md) · [升级与迁移](docs/migration.zh-CN.md) · [升級與遷移](docs/migration.zh-TW.md) · [Release downloads](https://github.com/sqkkyzx/ecoflow-exporter/releases)

## v0.8.0 · 2026-12-30

- Added [50 optional device readings](docs/metrics.md) for battery health, cells, ports, limits, alarms, AC output voltage and power converter temperatures. Only fresh values appear. Additional readings do not trigger reads or change AC event detection.
- During a [six-minute hardware test](docs/development/validation.md), two R655 devices each reported 55 of the 58 supported readings. One R651 reported all 58. Availability varies by firmware and reporting interval.
- Added ten battery and cell panels to the [Grafana example](examples/grafana.json) and a battery summary to the Mac probe.
- The [scrape example](vmagent.yml) accepts either `instance` or `device_name` to distinguish devices sharing one exporter address.

## v0.7.0 · 2026-12-30

- Enabled live readings and on-demand reads for RIVER 3 (`R651`) in the exporter and Mac probe. The [mainland China hardware test](docs/development/validation.md) used the existing RIVER 3 decoder. The UPS variant (`R655`) keeps its own model label.
- Existing scrape jobs, metric names and alert rules work unchanged. The native AC flag may arrive after the first power readings. Check [the upgrade guide](docs/migration.md) for readiness.

## v0.6.0 · 2026-12-15

- Devices with the same API host, account and password share one app login and MQTT connection per exporter process. Device capacity, idle expiry and event history still apply per SN.
- Retry individual subscriptions independently. A shared disconnect clears live readings for every affected device and breaks AC event pairing.
- Refresh MQTT credentials on authorization rejection or before reconnecting with old credentials. The new `ECOFLOW_MQTT_CREDENTIAL_TTL_SECONDS` defaults to 86400. Stable connections stay open. Network retries use bounded exponential backoff with jitter.
- Added `ecoflow_exporter_account_sessions` and `ecoflow_exporter_mqtt_connections` on `/metrics`. See the [upgrade guide](docs/migration.md) before aggregating per-device counters.
- Moved runtime modules into [ecoflow_exporter/](ecoflow_exporter/) and offline exporter tests into [tests/](tests/). The CLI remains `python exporter.py`. Update direct imports of internal modules, for example `from ecoflow_exporter.config import Config`.

## v0.5.0 · 2026-12-14

- Added a model hint and its source in `ecoflow_device_info`, the Mac probe and the Grafana dashboard.
- **Compatibility change.** Only `R655` and `R654` prefixes enable live readings and on-demand reads. Unknown, identification-only or conflicting devices report `probe_success=0`. Check [device support](docs/devices.md) before trying this build.
- Separated the three quick starts and user guides from the [contributor documentation](CONTRIBUTING.md). The quick starts use the v0.5.0 image.

## v0.4.0 · 2026-12-14

- Added `ecoflow_ac_output_energy_wh` from the device’s cumulative AC output reading. The dashboard displays kWh, and the Mac probe displays Wh.
- The reading is optional and can decrease. Missing energy data does not affect readiness. See [power and energy](docs/metrics.md) before using it in queries.

## v0.3.0 · 2026-12-14

- Exposed per-device collection states, last success and failure times, MQTT rejection codes and reconnect reasons on `/probe`.
- Added version and build metadata to `/metrics` and published English, Simplified Chinese and Traditional Chinese homepages.

## v0.2.0 · 2026-12-14

- **Migration required for v0.1.1.** Moved account credentials to HTTP Basic Auth, disabled URL credentials by default and added optional HTTPS. The Compose host port defaults to loopback. See the [migration steps](docs/migration.md).
- Added AC interruption and restoration counters, event times and the last complete duration, plus optional alert rules and a Grafana dashboard.

## v0.1.1 · 2026-12-13

- Improved battery decoding, field freshness, on-demand reads and session recovery for RIVER 3 devices.
- Updated container checks to wait for the exporter to start.
