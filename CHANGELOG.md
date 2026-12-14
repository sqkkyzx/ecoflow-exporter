# Changelog

[Upgrade guide](docs/migration.md) · [升级与迁移](docs/migration.zh-CN.md) · [升級與遷移](docs/migration.zh-TW.md) · [Release downloads](https://github.com/sqkkyzx/ecoflow-exporter/releases)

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
