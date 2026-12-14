# Troubleshooting

**English** · [简体中文](troubleshooting.zh-CN.md) · [繁體中文](troubleshooting.zh-TW.md) · [Home](../README.md)

Start with one target. Replace `ecoflow` and `home-ups` with its job and instance. Run the queries in order in Prometheus or VictoriaMetrics.

When sharing diagnostics, include only the version, time, state and sanitized error codes. Remove credentials, tokens, full SNs, scrape URLs and raw messages. See [Configuration](configuration.md) for target settings.

## 1. Can the scraper reach the target?

```promql
up{job="ecoflow",instance="home-ups"}
```

- **1** means the scrape succeeded. Continue to step 2.
- **0** means the scrape failed. Check the target's last error and HTTP status below.
- **No series** means the query found no target. Check the selected data source, job, instance and active scraper configuration. Confirm that the device job scrapes `/probe` and keeps `sn` as a target label. To detect five minutes without a scrape status, use the following query.

```promql
absent_over_time(up{job="ecoflow",instance="home-ups"}[5m])
```

**No HTTP response.** From the scraper's network, check the exporter address, port, scheme and `/healthz`. A host binding of `127.0.0.1` only accepts connections on that host. For HTTPS, check certificate expiry, the trusted CA and the name in the certificate's SAN. Keep verification enabled. See [Deployment](deployment.md).

| HTTP result | What to check |
|---|---|
| 200 on `/probe` | The request was accepted. Check `probe_success` even if the status is 200. |
| 400 | Check the SN, region, account format and alias. Use `sn` once and only the optional `device_name` and `api_host` parameters. Remove duplicate or unknown keys and URL credentials. See [Migration](migration.md). |
| 401 | Send one valid Basic Auth header with the account as username and the app password as password. Check that the proxy forwards `Authorization`. The exporter rejects missing, duplicate or malformed headers before cloud login. |
| 404 | Check the path and reverse proxy rewrite. The device path is `/probe` without a trailing slash. |
| 414 | The request URI is too long. Check relabeling and remove unintended parameters. |
| 503 on `/probe` | For `session pool full`, check the capacity guidance below. For `exporter stopping`, wait for `/healthz` to recover. For `probe unavailable`, check the exporter log for a session startup or probe error. |
| 503 on `/healthz` | The service is stopping. Check container status and startup logs. |
| 503 on `/readyz` | No session is ready. Confirm that device scrapes have started and check each target below. A 200 here requires only one ready device. |

**Only new targets fail.** Check `ecoflow_exporter_sessions` and `ecoflow_exporter_sessions_rejected_total` on `/metrics`. Compare active sessions with `ECOFLOW_MAX_SESSIONS` (default 16). A changed password needs another slot until the old session expires. Allow idle sessions to expire or size the pool for your targets. Keep `ECOFLOW_SESSION_TTL_SECONDS` (default 300) comfortably above the scrape interval to avoid repeated logins and lost event history.

## 2. Are the core readings ready?

```promql
probe_success{job="ecoflow",instance="home-ups"}
```

**1** means battery charge and the AC flag are valid and fresh. If an optional reading is missing, go to step 4. **0** means at least one requirement is unmet. Wait a few scrapes after startup, then check the state. If this series is absent despite `up=1`, verify that you selected the device job and no metric filter dropped `probe_success`.

## 3. Where did collection stop?

```promql
ecoflow_collection_state{job="ecoflow",instance="home-ups"} == 1
```

Read the current `state` label. For a fleet view, use `ecoflow_collection_state{job="ecoflow",state!="ready"} == 1`.

| State | Meaning and action |
|---|---|
| `starting`, `login`, `certification` | Starting the session, signing in or obtaining MQTT credentials. If this persists, check login and credential request attempts in the [metrics reference](metrics.md). |
| `connecting`, `subscribing` | Connecting to MQTT or waiting for subscription acknowledgement. Check outbound connectivity if these phases repeat. |
| `login_failed` | Check the region, account and app password. Inspect the log for DNS, TLS, timeout, HTTP status or API rejection. Authentication retries are delayed by default. |
| `certification_failed` | Login completed but MQTT credentials were unavailable. Check API reachability and account access. |
| `connect_failed`, `connect_timeout` | The MQTT connection failed or timed out. Check DNS, outbound TLS access to the broker, local time and trusted roots. |
| `connect_rejected` | The broker rejected the connection. Check the rejection code for `operation="connect"`. |
| `subscription_failed`, `subscription_timeout` | The subscription request failed, the connection dropped before acknowledgement or the reply timed out. Check whether other devices on the same account are still ready. |
| `subscription_rejected` | Check which operation was rejected, then verify the region, SN and the account's access to that device. This alone cannot establish a password error. |
| `unsupported_model` | The subscription succeeded but the SN prefix does not enable telemetry. Check the [device table](devices.md). A product ID alone cannot enable readings. |
| `model_conflict` | Known model identifiers disagree. Verify the SN against the device and correct any target error. A conflict persists across MQTT reconnects until the session is retired. |
| `waiting_data`, `no_data` | No decodable live fields have arrived. After `ECOFLOW_STALE_SECONDS` the state changes to `no_data`. Check device Wi-Fi and compare live messages with cached replies. Neither state proves the device is offline. |
| `incomplete_data`, `stale_data` | A core field is missing or invalid, or a previous core reading expired. Identify the field in step 4. |
| `disconnected` | MQTT dropped after subscription. Check reconnect attempts and wait for new live reports. |
| `internal_error` | Record the build version and sanitized error type. Check whether the next attempt recovers. |
| `ready` | Both core readings are available. An AC flag of 0 is valid. |

For a rejection, inspect the operation and its code.

```promql
ecoflow_mqtt_last_rejection_code{job="ecoflow",instance="home-ups"}
```

`property` refers to live reports. Code 128 for `get_reply` means the broker refused the read-reply subscription. A rejection code or `ecoflow_last_failure_timestamp_seconds` can remain visible after recovery. Check the current state and `ecoflow_last_success_timestamp_seconds` before treating it as an active failure.

### One device or the whole account?

- **One device fails.** If another device sharing the connection stays ready, check the affected SN and its permissions. For a rejected subscription, the exporter delays that device’s retry by `ECOFLOW_AUTH_RETRY_SECONDS` (default 300 seconds). If the request times out or cannot enter the local queue, the exporter backs off for that device only. A silent device has its own read cooldown.
- **All devices fail.** If the broker explicitly rejects subscriptions for every active device on the connection, the exporter refreshes MQTT credentials and reconnects subject to the authentication cooldown. For `connect_rejected` codes 134 and 135, it first tries the existing login token. Check [credential and retry settings](configuration.md#reconnects-and-mqtt-credentials). A shared disconnect clears live readings for every device on that connection. Wait for fresh reports after reconnection.

### Check the model when readings are blocked

Since **v0.5.0**, `unsupported_model` and `model_conflict` both give `probe_success=0`. The exporter omits physical readings and sends no GETs. Check the `identification` label on `ecoflow_device_info`.

```promql
ecoflow_device_info{job="ecoflow",instance="home-ups"}
```

If the model query returns no results, check `ecoflow_exporter_build_info` on `/metrics`. **v0.4.0** has no model metric or model states. On **v0.5.0** or later, confirm that the scraper keeps the metric and that you selected the correct device job.

## 4. Which field is missing?

```promql
ecoflow_metric_available{job="ecoflow",instance="home-ups"} == 0
```

```promql
ecoflow_metric_age_seconds{job="ecoflow",instance="home-ups"}
```

| Symptom | Next check |
|---|---|
| A field has no age | The session has no valid timestamped reading for this field. Check `ecoflow_live_messages_total`, `ecoflow_cached_messages_total` and `ecoflow_decode_errors_total`. Read replies alone cannot refresh a reading. |
| An age exceeds the limit | Check which field stopped updating and whether `ecoflow_read_requests_total` and `ecoflow_read_errors_total` increase. Allow for the cooldown. A successful enqueue does not confirm a live reply. |
| AC appears off | Check `ecoflow_ac_connected` and availability for `metric="ac_connected"`. Zero input power, zero voltage or a lost MQTT connection cannot establish a mains outage. |
| A brief outage has no duration | Check the [AC event counters](metrics.md). Missing transitions or a gap in valid reports can prevent pairing. Keep unknown durations blank. |
| Energy is blank or a custom alert fires | Check `metric="ac_output_energy_wh"`. Energy is optional. Scope core alerts to `battery_soc_percent` and `ac_connected`. |
| Queries work but Grafana is blank | Check the selected job and instance, unique aliases, the retained `sn` label and duplicate scraper replicas. See the [dashboard guide](../examples/GRAFANA.md). |
