# Upgrading EcoFlow Exporter

**English** · [简体中文](migration.zh-CN.md) · [繁體中文](migration.zh-TW.md) · [Home](../README.md)

The [quick start](../README.md) pins the Compose file and image to **v0.8.0**. The default `latest` tag follows successful builds of `main` and can change independently of a release. Check the running image before applying the steps for your version.

## Before upgrading

1. Save the previous image tag or digest, Compose files, `.env`, scraper settings and any local dashboard or rule changes privately. Keep the existing TLS files.
2. Compare your setup with [deployment](deployment.md) and [scrape settings](configuration.md). Preserve the intended bind address, port, protocol and certificate trust. An exported shell variable overrides `.env`.
3. A restart resets session counters and the latest AC events. Events during the gap may be missed. Stored samples remain in your monitoring backend.

If you use a floating tag such as `latest`, keep the running image and record its actual repository digest before pulling. The v0.1.1 Compose file hardcodes `latest`. For rollback, pin the old `image` field to the saved digest, for example `ghcr.io/sqkkyzx/ecoflow-exporter@sha256:<digest>`.

## From v0.7.0 to v0.8.0

Keep your existing Basic Auth jobs and [example alerts](../examples/ALERTS.md). The eight existing device metrics retain their names, units and labels. The [50 optional readings](metrics.md#optional-readings-on-probe) do not trigger extra GETs or change the SOC and AC checks for `probe_success`.

- **Storage and alerts.** Allow up to 200 additional time series per device, including each reading’s availability, age and receipt time. Restrict custom alerts on `ecoflow_metric_available` to the `metric` values you require. AC output voltage and converter temperatures can expire between reports. Leave gaps for unavailable readings.
- **Target aliases.** Keep existing labels for continuity. The updated [scrape example](configuration.md) preserves a nonempty `instance` and uses `device_name` if it is missing. When both are set, `device_name` supplies the exporter’s `device` label. Check that each device sharing one exporter address has a unique `instance` within its job.
- **Dashboard.** Import the [v0.8.0 Grafana dashboard](https://raw.githubusercontent.com/sqkkyzx/ecoflow-exporter/v0.8.0/examples/grafana.json) to add battery and cell panels. If you roll back to v0.7.0, the new panels receive no further readings.

## From v0.6.0 to v0.7.0

RIVER 3 devices with the `R651` prefix now use the same scrape settings as `R655`. Keep your existing Basic Auth jobs, labels and alert rules. For a new device, add its full SN and a unique alias to the [scrape configuration](configuration.md).

Check for `model="RIVER 3"` on `ecoflow_device_info`. Power may appear before the native AC input flag. Wait for `probe_success=1` to confirm fresh battery and AC readings. Rolling back to v0.6.0 disables live readings and on-demand reads for `R651`.

## From v0.5.0 to v0.6.0

Keep your Basic Auth jobs, SNs, aliases and alert rules. Devices with the same API host, account and password now share one cloud login and MQTT connection per exporter process. Each device still needs a slot in `ECOFLOW_MAX_SESSIONS`. When rotating a password, allow space for the old and new device sessions to overlap until idle eviction.

Check `probe_success` for **each device**. A subscription rejection or timeout can affect one device while others stay ready. A shared disconnect clears live readings for all devices on that connection. AC counters survive reconnects, but event pairing starts over with the next valid flag.

On `/metrics`, compare `ecoflow_exporter_sessions` (devices) with `ecoflow_exporter_account_sessions` (accounts, including retries) and `ecoflow_exporter_mqtt_connections` (connected accounts). On `/probe`, avoid summing login, credential and connection attempts across devices. The same operation can appear on multiple devices.

The new `ECOFLOW_MQTT_CREDENTIAL_TTL_SECONDS` defaults to `86400`. Older Compose files use the exporter default. To override it, forward this variable to the container as in [compose.yaml](../compose.yaml). See [reconnects and MQTT credentials](configuration.md#reconnects-and-mqtt-credentials).

## From v0.4.0 to v0.5.0

**Check the [SN prefix of every target](devices.md) before upgrading from any version.** Only `R655` and `R654` enable live readings and on-demand reads in v0.5.0. Support for `R654` is experimental. For supported devices you can keep your v0.4.0 Basic Auth jobs, labels and rules.

If a prefix is unsupported or the reported product ID conflicts with it, previously visible readings may disappear. After MQTT subscription, `ecoflow_collection_state` shows `unsupported_model` or `model_conflict`. The exporter omits physical readings and sends no GET requests. You may see `up=1` with `probe_success=0`. The [example rules](../examples/ALERTS.md) can then trigger `EcoFlowTelemetryUnavailable` after two minutes.

The new `ecoflow_device_info` metric carries the model and its identification source separately from existing series. To display it, import the updated [Grafana dashboard](../examples/GRAFANA.md) manually after upgrading. The model table stays empty with v0.4.0.

## Additional steps for v0.2.0 and v0.3.0

Keep the existing Basic Auth job and apply the v0.5.0 compatibility check above. Version v0.3.0 added `ecoflow_collection_state` on `/probe` and `ecoflow_exporter_build_info` on `/metrics`. Version v0.4.0 added the optional `ecoflow_ac_output_energy_wh` gauge. This reading can decrease or be absent while core data is fresh. If a custom alert checks every `ecoflow_metric_available` series, limit it to the fields you require.

## From v0.1.1 to Basic Auth

Version v0.1.1 used URL credentials. Starting with v0.2.0, `/probe` expects Basic Auth by default. Update both ends together if possible.

1. Group devices by account. Move `account` and `password` out of target labels into the job’s `basic_auth` as `username` and `password`, or use credential files. Remove the `__param_account` and `__param_password` rules. Set `follow_redirects: false`.
2. Keep the copy from `sn` to `__param_sn`. Remove `sn` from `labeldrop` and stop copying the SN to `instance`. Set `instance` to a unique alias and copy it to `__param_device_name`. Update dashboards and rules that used `instance` for serial numbers to query `sn`.
3. Update [Compose](../compose.yaml). Its default port binding is loopback. If the scraper runs elsewhere, select a reachable address and a protected connection. Basic Auth over plain HTTP exposes credentials in transit.

**Staged migration.** If you must upgrade the exporter first, temporarily set `EXPORTER_ALLOW_LEGACY_QUERY=true` in the updated deployment. The old Compose file does not forward this setting. Never send URL credentials and the authorization header in one request. The switch is independent of TLS. After reloading the scraper, verify that only the SN and non-secret parameters remain in the target URL. Set `EXPORTER_ALLOW_LEGACY_QUERY=false` and recreate the exporter. Historical labels and access logs are unchanged.

## Apply and verify v0.8.0

Update the `EXPORTER_IMAGE` line in the deployment’s `.env` and keep the other settings. Run the commands from the Compose directory.

```dotenv
EXPORTER_IMAGE=ghcr.io/sqkkyzx/ecoflow-exporter:v0.8.0
```

Use the same project name and Compose files for every command. For deployments using the [HTTPS override](../compose.https.yaml), replace `docker compose` below with `docker compose -f compose.yaml -f compose.https.yaml` throughout. Omitting the override when `EXPORTER_TLS_ENABLED` is unset switches the service back to HTTP.

```sh
docker compose config --quiet
docker compose pull ecoflow-exporter
docker compose up -d --wait ecoflow-exporter
docker compose ps
```

Reload any changed scraper settings. Check `ecoflow_exporter_build_info` on `/metrics` for `version="0.8.0"`, then query each device using its actual `job` and `instance`. Both checks should return `1` once a supported device has fresh battery and AC data.

```promql
up{job="ecoflow",instance="home-ups"}
```

```promql
probe_success{job="ecoflow",instance="home-ups"}
```

Inspect `model`, `series` and `identification` separately. The exporter can infer a model from the SN before login, so this metric alone cannot confirm live collection.

```promql
ecoflow_device_info{job="ecoflow",instance="home-ups"}
```

If the checks fail, see [troubleshooting](troubleshooting.md). To roll back, restore the previous image reference and matching Compose and scraper settings together, recreate the service and reload the scraper. A return to v0.1.1 also restores its URL credential exposure.
