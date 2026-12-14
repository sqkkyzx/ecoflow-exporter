# EcoFlow RIVER 3 UPS Exporter

**English** · [简体中文](README.zh-CN.md) · [繁體中文](README.zh-TW.md)

Monitor battery charge, AC input status and power even when the EcoFlow app is closed. The exporter reads telemetry from EcoFlow's MQTT service and exposes Prometheus metrics on port `9098`. Your monitoring system handles alerts and notifications.

The primary test device is the **RIVER 3 UPS (R655)** in mainland China. The R654 may work with the same schema. Other models, regions and firmware versions remain unverified. This unofficial, read-only exporter depends on device Wi-Fi, internet access and the app's private cloud API.

```text
RIVER 3 UPS → EcoFlow MQTT cloud → exporter :9098/probe ← vmagent → VictoriaMetrics
                                                                     ↓
                                                            vmalert / Grafana
```

**New in v0.4.0.** The [AC output energy reading](#ac-output-energy) shows how much energy the device has delivered to AC loads. Existing v0.3.0 scrape settings, labels and alert rules still work.

**Troubleshooting.** If `/probe` returns HTTP 200 but the battery reading is missing, check [`ecoflow_collection_state`](#collection-diagnostics). It distinguishes login in progress, rejected subscriptions, missing reports and stale readings.

**Brief AC interruptions.** Both ends of a 15-second scrape interval can show AC connected. If the exporter receives a continuous sequence of valid `1 → 0 → 1` reports in between, the next scrape shows one interruption, one restoration and the duration. The repository includes [eight optional alert rules](examples/ALERTS.md) and a [Grafana dashboard](examples/GRAFANA.md).

**What the flag means.** The exporter records the device's AC charger connection flag. It cannot reconstruct events the cloud never delivered. Monitor connectivity separately and compare the flag with actual mains power on your device before relying on it for outage alerts. See [validation results](VALIDATION.md).

## 1. Choose HTTP or HTTPS

Since v0.2.0, `/probe` accepts EcoFlow credentials in the HTTP Basic `Authorization` header and rejects URL credentials by default. Version v0.1.1 used a different format. Both examples below use the published `v0.4.0` image for Linux AMD64 and ARM64. Run one of them from the directory containing [compose.yaml](compose.yaml). To keep your choice across shell sessions, put the values of `EXPORTER_IMAGE` and `EXPORTER_TLS_ENABLED` in `.env`.

[Compose](compose.yaml) defaults to HTTP. In `.env`, set `EXPORTER_TLS_ENABLED=false` to disable TLS or `true` to serve HTTPS on the same port. Run `docker compose up -d` after changing the setting. The exporter never chooses a protocol based on the client's IP address or subnet. **HTTP leaves Basic Auth credentials unencrypted.** If you use a VPN, check that it protects the entire scrape path.

### HTTP

To change the host address or port, edit `.env` using [.env.example](.env.example) as a reference. The exporter needs no EcoFlow credentials or serial numbers in this file.

```sh
export EXPORTER_IMAGE=ghcr.io/sqkkyzx/ecoflow-exporter:v0.4.0
export EXPORTER_TLS_ENABLED=false
docker compose config --quiet
docker compose up -d --wait
docker compose ps
curl -fsS http://127.0.0.1:9098/healthz
```

| Where the scraper runs | Address to scrape |
|---|---|
| Directly on the Docker host | With the default `EXPORTER_BIND_IP=127.0.0.1`, use `127.0.0.1:9098` |
| On the same Docker network | Use `ecoflow-exporter:9098` directly. Publishing a host port is optional |
| On another host, LAN or VPN | Set `EXPORTER_BIND_IP` to an IP assigned to the Docker host. Use that address or its DNS name for scraping and checks |

`EXPORTER_BIND_IP` only controls where Docker publishes the port. It cannot restrict which clients connect. `0.0.0.0` publishes on every IPv4 interface. Restrict access with firewall rules, VPN ACLs or a proxy. The container's `EXPORTER_LISTEN` address is independent of the host port mapping.

### Direct HTTPS with an optional self-signed certificate

The exporter can serve HTTPS on `9098` without a reverse proxy. The same setting applies to `/probe`, `/metrics` and health checks. Each scraper controls server certificate verification independently. The exporter never reads or changes scraper settings. Skipping verification leaves the server's identity unconfirmed.

**Generate a self-signed certificate with Docker.** If you have a PEM certificate chain with the server certificate first and a matching unencrypted private key, place them at the paths below and skip this command.

```sh
docker run --rm --network none --user 0:0 -v "$PWD/secrets/exporter-tls:/run/exporter-tls" ghcr.io/sqkkyzx/ecoflow-exporter:v0.4.0 --generate-tls
```

The [generator](scripts/generate_tls.py) writes `secrets/exporter-tls/tls.crt` and `tls.key` and prints the SHA-256 fingerprint and expiration date. The default subject alternative name (SAN) is `DNS:ecoflow-exporter`. The certificate lasts 365 days and the key has mode `0600`. The generator refuses to overwrite files. Restarts preserve the existing pair. To use a different DNS name or IP, append `--server-name ups.example.internal` or `--server-name 192.0.2.10` when generating the certificate.

The one-off container runs as root to write to the mounted directory. It assigns only the new private key to `10001:10001` and exits. The service runs as `10001:10001` with the directory mounted read-only. If you supply files or run `python3 scripts/generate_tls.py` on the host, make sure that user can traverse the directory and read both files. Keep the key private.

**Start and verify HTTPS.** These commands assume the default name, address and port. If you changed the SAN, set `EXPORTER_TLS_SERVER_NAME` to match it for the container health check.

```sh
export EXPORTER_IMAGE=ghcr.io/sqkkyzx/ecoflow-exporter:v0.4.0
export EXPORTER_TLS_ENABLED=true
docker compose config --quiet
docker compose up -d --wait
curl -fsS --noproxy '*' --cacert secrets/exporter-tls/tls.crt \
  --resolve ecoflow-exporter:9098:127.0.0.1 https://ecoflow-exporter:9098/healthz
```

With `EXPORTER_TLS_ENABLED=true`, the default paths are `/run/exporter-tls/tls.crt` and `/run/exporter-tls/tls.key`. For native Python or `docker run`, set both `EXPORTER_TLS_CERT_FILE` and `EXPORTER_TLS_KEY_FILE` to use different paths. Missing, unreadable or mismatched files prevent startup. Setting the switch to `false` ignores the paths. If the switch is unset, supplying both paths still enables TLS. The [legacy Compose override](compose.https.yaml) also enables TLS when the switch is unset.

**Compatibility.** Prometheus and vmagent have both been tested with HTTP, HTTPS with verification, and HTTPS with verification disabled. See [validation results](VALIDATION.md). To trust the self-signed certificate, distribute only `tls.crt`. Keep `tls.key` on the exporter host.

**Rotation.** Before expiry, generate a new pair with the same SAN. For Docker, change the host side of the mount to `$PWD/secrets/exporter-tls-next` and keep `/run/exporter-tls` as the container path. For native Python, use `--output-dir secrets/exporter-tls-next`. Add both public certificates to the scraper's `ca_file` and reload it. Replace the server certificate and key, verify permissions and recreate the exporter container. After a successful scrape, remove the old certificate from the trust file and reload. For single-file bind mounts, check that the container sees the replacement.

## 2. Identify devices in vmagent or Prometheus

**Use one job per account.** All devices in that job share the Basic Auth credentials. Set `username` to the EcoFlow account alone, using the phone number for a mainland China account. Set `password` to the app password, which may contain colons. SMS codes cannot replace it. Both fields support inline YAML values or files. Give each device its full serial number in `labels.sn` and a readable alias in `instance`.

Copy [vmagent.yml](vmagent.yml) to a private directory outside the repository before entering credentials. Limit access to configuration files, backups and scraper administration pages. Use single quotes for YAML strings and escape a literal single quote by doubling it (`''`).

**Visibility.** The SN appears in the configuration, scrape URL, targets page and stored metric labels. Proxy access logs may also contain it. In our tests with inline credentials, Prometheus `/api/v1/status/config` and vmagent `/config` displayed the username and masked the password. Credential files also hid the username on those pages. The SN remained visible.

Add the job below to your existing `scrape_configs` and keep your remote write settings. The example assumes HTTP on a shared Docker network. Adjust `targets` for the network you use and match the scheme to your exporter.

```yaml
scrape_configs:
  - job_name: ecoflow
    scheme: http
    metrics_path: /probe
    follow_redirects: false
    basic_auth:
      username: 'YOUR_CN_PHONE_NUMBER'
      password: 'YOUR_ECOFLOW_APP_PASSWORD'
    static_configs:
      - targets: ['ecoflow-exporter:9098']
        labels:
          sn: 'YOUR_DEVICE_SN'
          instance: home-ups
    relabel_configs:
      - source_labels: [sn]
        target_label: __param_sn
      - source_labels: [instance]
        target_label: __param_device_name
```

To read the credentials from files, replace the entire `basic_auth` block above with this block at the same indentation level.

```yaml
basic_auth:
  username_file: /run/secrets/ecoflow/home-ups.username
  password_file: /run/secrets/ecoflow/home-ups.password
```

Put a single UTF-8 line in each file, without quotes. The paths belong to the scraper and do not need to be mounted into the exporter. Choose either `username` or `username_file` and either `password` or `password_file`. If the password starts or ends with spaces, use a quoted inline value to avoid trimming by the scraper.

- The scraper copies `sn` to `__param_sn` and `instance` to `__param_device_name`. The request looks like `/probe?device_name=home-ups&sn=YOUR_DEVICE_SN`. The exporter returns the alias as `device`. The scraper retains `sn` and `instance` as labels. The raw `/probe` response omits the SN.
- To add a device under the same account, add another `targets` and `labels` entry to `static_configs` with its own `sn` and `instance`. Use a separate job for a different account. Override the mainland China API host with `params.api_host` if needed.
- Basic Auth carries the device account credentials. The exporter keeps the data needed to reconnect in session memory, with no account list or password file on the exporter. HTTP 200 means the request was accepted. Check `ecoflow_login_success` for the cloud login result. Restrict network access separately and keep `Authorization` out of proxy logs.
- Use `follow_redirects: false`. Scrape `/metrics` in a separate job without device credentials for pool and build information. See the [Prometheus HTTP configuration](https://prometheus.io/docs/prometheus/latest/configuration/configuration/#http_config) and [vmagent documentation](https://docs.victoriametrics.com/victoriametrics/vmagent/).

### Migrating from v0.1.1

1. Move `account` and `password` out of device labels into the job's `basic_auth` block. Remove the `__param_account` and `__param_password` rules. Keep the rule that copies `sn` to `__param_sn` and remove `sn` from `labeldrop`. Remove any rule that sets `instance` from the serial number. Use the alias for `instance` as shown above. Use `sn` for queries that depend on the serial number. For cross-host scrapes, publish on a reachable host address.
2. Switch both ends together or upgrade the exporter first with `EXPORTER_ALLOW_LEGACY_QUERY=true` temporarily. Update `compose.yaml` first or pass the setting directly into the container. The old Compose file ignores the new switch in `.env`. This switch only permits legacy URL credentials and works independently of TLS. Old URLs may still appear in logs and on target pages.
3. Reload the scraper and verify that the target URL contains `sn` but no account or password. Check `up` and `probe_success`, then disable the compatibility switch and recreate the exporter container. Historical labels and access logs remain in place.

## 3. Check readings and alerts

The first scrape may return HTTP 200 while the exporter is still logging in or subscribing. After a few scrapes, check the following queries in VictoriaMetrics or Prometheus.

| Query | Interpretation |
|---|---|
| `up{job="ecoflow"}` | 1 means the scrape succeeded. For 0, check connectivity, the port and the request parameters |
| `probe_success{job="ecoflow"}` | 1 means MQTT is connected and subscribed, and both battery charge and the AC flag are valid and fresh |
| `ecoflow_battery_soc_percent{job="ecoflow",sn="YOUR_DEVICE_SN"}` | Battery charge for one device, selected by its full SN |
| `ecoflow_battery_soc_percent{job="ecoflow"} < 30` | Battery below 30%. The example rules escalate below 10% |
| `ecoflow_ac_connected{job="ecoflow"} == 0` | The device reports AC disconnected. Verify the flag against mains power on your device before relying on this alert |
| `increase(ecoflow_ac_outages_total{job="ecoflow"}[2m]) > 0` | At least one observed AC disconnection in the past two minutes. Requires sufficient samples |
| `ecoflow_metric_available{job="ecoflow",metric="ac_connected"} == 0` | AC status is unknown or stale. Alert on this separately |
| `absent_over_time(up{job="ecoflow",instance="home-ups"}[5m])` | No scrape status for this target for five minutes. Replace `home-ups` with your alias |

### Optional alerts and dashboard

- The [alert rules](examples/vmalert.yml) cover disconnected AC, brief interruptions, two battery thresholds, lost MQTT connectivity, missing or stale data, scrape failures and missing targets. They assume 15-second scrape and evaluation intervals. The missing-target rule checks `home-ups` by default. Review the [alert guide](examples/ALERTS.md) before enabling it.
- The [Grafana dashboard](examples/grafana.json) shows battery charge, power, AC output energy, AC events and collection health per device. See the [import guide](examples/GRAFANA.md).
- Both examples are independent of the exporter. Deploying it leaves your rules, dashboards and notification settings untouched.

### How AC events are counted

| Metric | When it changes |
|---|---|
| `ecoflow_ac_outages_total` | Increments when the valid AC flag changes from 1 to 0 |
| `ecoflow_ac_restores_total` | Increments when the valid AC flag changes from 0 to 1 |
| `ecoflow_ac_last_outage_timestamp_seconds` | Local receipt time of the most recent disconnection, in Unix seconds |
| `ecoflow_ac_last_restore_timestamp_seconds` | Local receipt time of the most recent restoration, in Unix seconds |
| `ecoflow_ac_last_outage_duration_seconds` | Elapsed time between the latest disconnection and restoration, only when both events can be paired |

The first valid reading establishes a baseline. If AC is already disconnected at startup, `ecoflow_ac_connected` is 0. A later restoration counts, but its duration is unknown. Repeated valid flags keep the observation continuous. Cached messages, replies and unrelated fields cannot refresh the flag.

A lost connection, invalid flag, stale previous reading or clock rollback breaks continuity. The next valid reading establishes a new baseline. Each new disconnection clears the previous duration. The exporter uses a monotonic clock to measure elapsed time.

Each device session stores its counters and latest events in memory. They survive MQTT reconnects. Idle eviction, a new session after a credential change or a process restart resets them. The counters accumulate all observed events, while timestamps and duration describe the latest ones. Restarting before the next scrape can lose events.

### HTTP endpoints

| Path | Behavior |
|---|---|
| `/probe` | Readings and diagnostics for one device. Returns 401 for missing or malformed Basic Auth, 400 for invalid parameters, mixed credentials or disabled URL credentials, and 503 for a new target when the pool is full, during shutdown or on session startup failure. A cloud login failure can still return 200. Check `probe_success` |
| `/metrics` | Build and pool statistics, including `ecoflow_exporter_build_info`, `ecoflow_exporter_sessions` and creation, reuse, eviction and rejection counters. Requires no device credentials and triggers no login |
| `/healthz` | Process liveness check used by Docker |
| `/readyz` | Returns 200 if at least one device has valid, fresh charge and AC readings, otherwise 503. Check `probe_success` per device |

### Collection diagnostics

Each `/probe` response contains a single `ecoflow_collection_state{state="…"} 1` sample. Query `ecoflow_collection_state{state!="ready"} == 1` to find devices awaiting fresh readings, then inspect `state`.

| `state` | What it means |
|---|---|
| `starting`, `login`, `certification`, `connecting`, `subscribing` | Starting up, logging in, obtaining MQTT credentials, connecting or waiting for subscription acknowledgement. These phases are normal on initial scrapes |
| `login_failed`, `certification_failed` | App login or MQTT credential retrieval failed. Check the logs for DNS, TLS, timeout, HTTP status or API rejection details |
| `connect_failed`, `connect_timeout`, `connect_rejected` | Connection failure, timeout or explicit broker rejection. For rejections, check the code for `operation="connect"` |
| `subscription_failed`, `subscription_timeout`, `subscription_rejected` | The connection ended before subscription completed, the acknowledgement timed out, or the broker rejected a subscription. Check the region, account access and SN. A subscription rejection alone cannot establish that the password is wrong |
| `waiting_data`, `no_data` | No decodable live fields have arrived since subscribing. After `ECOFLOW_STALE_SECONDS` the state changes from waiting to no data. Neither state confirms that the device is offline |
| `incomplete_data`, `stale_data` | Charge or AC readings are missing, invalid or stale. Check `ecoflow_metric_available` and `ecoflow_metric_age_seconds` for each field |
| `disconnected`, `internal_error` | The connection dropped after a successful subscription, or the collector encountered an internal error |
| `ready` | Both battery charge and AC status are available, so `probe_success=1`. A device reporting AC disconnected can still be ready |

**Session history.** These metrics survive reconnects and reset when the session is evicted or the process restarts. Reading a snapshot never increments the failure count or refreshes a timestamp.

| `/probe` metric | Meaning |
|---|---|
| `ecoflow_last_success_timestamp_seconds` | Local receipt time of the latest valid charge or AC update with both readings fresh. Omitted until the first success. Updates limited to power or energy, cached messages and read replies cannot advance it |
| `ecoflow_consecutive_failures` | Consecutive background failures during login, credential retrieval, connection or subscription, including disconnects. Resets when fresh core readings return. Staleness alone does not increment it |
| `ecoflow_last_failure_timestamp_seconds{reason="…"}` | Time and reason for the latest background failure, retained during retries and after recovery |
| `ecoflow_mqtt_last_rejection_code{operation="…"}` | Latest MQTT rejection codes. `connect` identifies the connection, `property` the live telemetry subscription and `get_reply` the read-reply subscription. Only rejected operations with a code appear |
| `ecoflow_mqtt_reconnects_by_reason_total{reason="…"}` | Actual reconnect attempts grouped by how the previous MQTT session ended. The sum equals `ecoflow_mqtt_reconnects_total`. The initial connection is excluded |

For example, `state="subscription_rejected"` with code 128 for `operation="get_reply"` means the broker rejected the read-reply subscription. If the current state is `ready`, a retained rejection code describes a past event. Logs omit full topics containing the SN.

**Build information.** On `/metrics`, `ecoflow_exporter_build_info` reports `version`, `revision` and `python_version`. Release builds embed the full Git commit SHA. Source runs and local images built without `VCS_REF` show `revision="unknown"`. To embed the revision from a clean Git checkout, run `docker build --build-arg VCS_REF="$(git rev-parse HEAD)" -t ecoflow-exporter:local .`.

### Telemetry and freshness

The `device` label comes from `device_name` and defaults to `river3`. Each field ages independently from its local receipt time, which may differ from the device's sampling time. The exporter omits missing, stale or disconnected readings and preserves valid zeros. **Zero watts of AC input cannot establish a mains outage.**

| Metric | Meaning |
|---|---|
| `ecoflow_battery_soc_percent`, `ecoflow_ac_connected` | Battery state of charge in percent and the native AC connection flag (1 connected, 0 disconnected) |
| `ecoflow_ac_input_power_watts`, `ecoflow_ac_output_power_watts` | AC input and output power, with output reported as an absolute value |
| `ecoflow_ac_output_energy_wh` | Device-reported cumulative energy delivered to AC loads in watt-hours (Wh) |
| `ecoflow_total_input_power_watts`, `ecoflow_total_output_power_watts`, `ecoflow_solar_input_power_watts` | Total input, absolute total output and solar input power |
| `ecoflow_metric_available`, `ecoflow_metric_age_seconds`, `ecoflow_metric_last_received_timestamp_seconds` | Availability, age and last receipt time per field, identified by `metric` |
| `ecoflow_login_success`, `ecoflow_mqtt_connected`, `ecoflow_mqtt_subscribed` | App login, MQTT connection and subscription status |
| `ecoflow_telemetry_available`, `ecoflow_last_live_received_timestamp_seconds` | Whether any supported reading is fresh and the time of the latest decoded live message |
| `ecoflow_read_requests_total` | Read attempts grouped by `reason="no_data"` or `reason="stale_data"` |
| `ecoflow_cached_messages_total`, `ecoflow_decode_errors_total` | Cached messages or replies, and decoding errors |

After subscribing, the exporter requests a read for `no_data` when it has no valid charge in the 0–100% range or the AC flag is missing or neither 0 nor 1. It requests a read for `stale_data` when charge, the AC flag or previously reported AC input or output power has expired. A fresh valid source satisfies its group. Power fields that have never appeared do not trigger reads. By default, a reading remains valid at exactly 120 seconds and expires after that.

The exporter sends only read-only Protobuf GET requests, with a default cooldown of 30 seconds after each attempt. There is no periodic polling while data is fresh. Retained messages, cloud snapshots and `get_reply` cannot refresh live readings. Disconnects clear old readings and trigger a reconnect. Authentication retries are rate-limited.

### AC output energy

The exporter reads the [display statistics](vendor/ef_river3.proto) item `STATISTICS_OBJECT_AC_OUT_ENERGY` (2) only when its value is present. Two R655 devices showed approximately 1 Wh per step in [testing](VALIDATION.md). The start date and reset behavior are unknown. The gauge follows the device even when the reading drops. It does not measure energy used during the selected time range, grid consumption or UPS losses.

To display the latest reading in kWh, use an instant query. Check availability separately.

```promql
ecoflow_ac_output_energy_wh{job="ecoflow"} / 1000
```

```promql
ecoflow_metric_available{job="ecoflow",metric="ac_output_energy_wh"}
```

This field ages independently. A missing or stale reading never triggers a read request or affects `probe_success`. If your own alerts match every `ecoflow_metric_available` series, limit them to the fields you require.

### Global settings

| Environment variable | Default | Purpose |
|---|---|---|
| `ECOFLOW_API_HOST` | `api-cn.ecoflow.com` | Default region host. Each target can override it with `api_host` |
| `EXPORTER_IMAGE` | `ghcr.io/sqkkyzx/ecoflow-exporter:latest` | Compose image. Set it to a local build to test development changes |
| `EXPORTER_BIND_IP` | `127.0.0.1` | Host address for the published port, independent of HTTP or HTTPS |
| `EXPORTER_ALLOW_LEGACY_QUERY` | `false` | Temporarily accept legacy URL credentials. Cannot be combined with an authentication header |
| `EXPORTER_TLS_ENABLED` | `false` | `true` enables HTTPS and `false` selects HTTP. Also accepts `1` and `0` |
| `EXPORTER_TLS_CERT_FILE`, `EXPORTER_TLS_KEY_FILE` | `/run/exporter-tls/tls.crt`, `/run/exporter-tls/tls.key` | Certificate and key when TLS is enabled. Override both paths together |
| `EXPORTER_TLS_SERVER_NAME` | `ecoflow-exporter` | Default SAN for generated certificates and the name checked by the container health check |
| `EXPORTER_PORT` | `9098` | Compose publishes the same port on the host and container by default |
| `EXPORTER_LISTEN` | `0.0.0.0` | Native Python bind address. Compose listens on all container interfaces |
| `ECOFLOW_STALE_SECONDS` | `120` | Maximum age of each reading in seconds |
| `ECOFLOW_READ_COOLDOWN_SECONDS` | `30` | Minimum time between read attempts |
| `ECOFLOW_RECONNECT_MIN_SECONDS`, `ECOFLOW_RECONNECT_MAX_SECONDS` | `5`, `300` | Initial and maximum reconnect backoff in seconds, plus jitter |
| `ECOFLOW_AUTH_RETRY_SECONDS` | `300` | Authentication retry delay in seconds |
| `ECOFLOW_SESSION_TTL_SECONDS` | `300` | Idle session lifetime. Keep it comfortably above the scrape interval |
| `ECOFLOW_MAX_SESSIONS` | `16` | Maximum number of cached target sessions |
| `LOG_LEVEL` | `INFO` | Logging level |

Requests with the same API host, account, password and SN reuse one MQTT session. Changing the alias alone does not create a new connection. Different devices or passwords use separate slots. The pool evicts sessions idle for at least the TTL before creating a new one. If the pool remains full, existing devices keep collecting. A new target receives HTTP 503 and `session pool full` without a login attempt. A password change also requires a free slot.

If you scrape `/metrics`, use `increase(ecoflow_exporter_sessions_rejected_total[5m]) > 0` to detect capacity limits. This counter includes only requests rejected because the pool was full. `ecoflow_exporter_sessions_evicted_total` counts idle evictions. All sessions share a 25-second shutdown deadline. Compose allows 30 seconds.

## Mac probe and validation

On macOS, double-click [start.command](probe/ecoflow-wifi-cloud-probe/start.command). Choose 1 to subscribe only, 6 to test on-demand reads with the app closed, or 5 to inspect the latest local results. **The terminal displays the password as you type.** The probe stores the phone number and SN in `config/profile.json` (mode `0600`), the password in macOS Keychain and results in `.agents/probe/results/`.

In a v0.1.1 test on macOS, native Python received live charge and AC status from a mainland China RIVER 3 UPS through `/probe`. Fifteen scrapes over 150 seconds required one login. In another run the AC flag was still missing at 90 seconds and available by 120 seconds. The flag later expired and the exporter requested a read and recovered. Allow time for startup and see the [validation results](VALIDATION.md) for the limits of these tests.

- [Validation results](VALIDATION.md) · [Testing guide](docs/TESTING.md) · [Mac probe guide](probe/ecoflow-wifi-cloud-probe/README.md)
- [Collection design](docs/FINAL_SOLUTION.md) · [Source map](docs/SOURCE_MAP.md) · [Development guide](AGENTS.md) · [Roadmap](TODO.md)
- [Apache 2.0 license](LICENSE) · [Protocol attribution](NOTICE) · [Third-party license](vendor/LICENSE)
