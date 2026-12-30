# Configure vmagent or Prometheus

**English** · [简体中文](configuration.zh-CN.md) · [繁體中文](configuration.zh-TW.md) · [Home](../README.md)

Run one `/probe` job per EcoFlow account. Every device in that job uses the same credentials and has its own serial number (SN) and alias. An optional `/metrics` job collects service information with no EcoFlow credentials.

Check the [device support table](devices.md) first. The exporter supports `R655`, `R651` and experimental `R654` in v0.8.0. All three use the same scrape settings. Check `probe_success` for fresh battery and AC readings.

## Prepare credentials

Edit a private copy of [vmagent.yml](../vmagent.yml) outside the repository. Keep the account and app password on the scraper. The exporter holds credentials in session memory for reconnects and does not persist them.

For mainland China, use the 11-digit phone number, optionally prefixed with `+86`. Use the app password, including any colons. SMS codes do not work. Choose one of these two blocks for each device job.

**Credential files.** Give the scraper read access to each file. Supply one UTF-8 line without surrounding quotes. For a containerized scraper, mount the files read-only inside that container.

```yaml
basic_auth:
  username_file: /run/secrets/ecoflow/home.username
  password_file: /run/secrets/ecoflow/home.password
```

**Inline values.** Replace the placeholders, keep the single quotes and double any literal single quote (`''`). Use this form for passwords with leading or trailing spaces, which file readers may trim.

```yaml
basic_auth:
  username: 'YOUR_CN_PHONE_NUMBER'
  password: 'YOUR_ECOFLOW_APP_PASSWORD'
```

Choose only one of `username` and `username_file`, and one of `password` and `password_file`. Basic Auth sends credentials in the `Authorization` header. HTTP leaves them unencrypted. See [Deployment and TLS](deployment.md) for a complete HTTPS example.

## Two accounts, three devices

This example assumes vmagent or Prometheus runs directly on the Docker host. Prepare the four credential files and replace the three SN placeholders. Keep only the jobs and devices you need. If you have an existing configuration, merge the jobs into `scrape_configs` and preserve your global and remote write settings.

```yaml
scrape_configs:
  - job_name: ecoflow
    scrape_interval: 15s
    scrape_timeout: 5s
    scheme: http
    metrics_path: /probe
    follow_redirects: false
    basic_auth:
      username_file: /run/secrets/ecoflow/home.username
      password_file: /run/secrets/ecoflow/home.password
    static_configs:
      - targets: ['127.0.0.1:9098']
        labels:
          sn: 'YOUR_HOME_UPS_SN'
          instance: home-ups
      - targets: ['127.0.0.1:9098']
        labels:
          sn: 'YOUR_DESK_UPS_SN'
          instance: desk-ups
    relabel_configs:
      - source_labels: [sn]
        target_label: __param_sn
      - source_labels: [instance, device_name]
        separator: "\t"
        regex: '\s*\t(.*\S.*)'
        target_label: instance
      - source_labels: [instance]
        regex: '(.*\S.*)'
        target_label: __param_device_name
      - source_labels: [device_name]
        regex: '(.*\S.*)'
        target_label: __param_device_name

  - job_name: ecoflow-office
    scrape_interval: 15s
    scrape_timeout: 5s
    scheme: http
    metrics_path: /probe
    follow_redirects: false
    basic_auth:
      username_file: /run/secrets/ecoflow/office.username
      password_file: /run/secrets/ecoflow/office.password
    static_configs:
      - targets: ['127.0.0.1:9098']
        labels:
          sn: 'YOUR_OFFICE_UPS_SN'
          instance: office-ups
    relabel_configs:
      - source_labels: [sn]
        target_label: __param_sn
      - source_labels: [instance, device_name]
        separator: "\t"
        regex: '\s*\t(.*\S.*)'
        target_label: instance
      - source_labels: [instance]
        regex: '(.*\S.*)'
        target_label: __param_device_name
      - source_labels: [device_name]
        regex: '(.*\S.*)'
        target_label: __param_device_name

  - job_name: ecoflow-exporter
    scrape_interval: 15s
    scrape_timeout: 5s
    scheme: http
    metrics_path: /metrics
    follow_redirects: false
    static_configs:
      - targets: ['127.0.0.1:9098']
```

For additional devices under the same account, repeat the entire `targets` and `labels` entry in that job. For a different account, copy a device job and give it a unique `job_name` and separate credentials. Adjust alert and dashboard job filters accordingly. To monitor only the exporter process, keep just the last job. It collects session counts and build information without starting an EcoFlow login.

## Three devices on one account

Use just the `ecoflow` job above. Replace its `static_configs` block with the following entries and keep the full `relabel_configs` block. The three devices share one exporter address. Give each one a distinct SN and alias.

```yaml
static_configs:
  - targets: ['127.0.0.1:9098']
    labels:
      sn: 'YOUR_HOME_UPS_SN'
      device_name: home-ups
  - targets: ['127.0.0.1:9098']
    labels:
      sn: 'YOUR_DESK_UPS_SN'
      device_name: desk-ups
  - targets: ['127.0.0.1:9098']
    labels:
      sn: 'YOUR_OFFICE_SN'
      device_name: office-river
```

Check `up{job="ecoflow"}` for three distinct `instance` values. The [dashboard](../examples/GRAFANA.md) and [alerts](../examples/ALERTS.md) use these aliases. List each expected alias in the missing-target rule.

## Target labels and region

| Setting | What to supply | What happens |
|---|---|---|
| `targets` | Exporter address reachable from the scraper | Use `ecoflow-exporter:9098` on a shared Docker network. Match `scheme` to the service. |
| `sn` | Full device SN, 8–40 letters or digits | The scraper copies it to `__param_sn` and keeps the original `sn` label. The exporter omits the SN from its response. |
| `instance` | Unique target alias within the job | The rules keep a nonempty `instance` and otherwise copy `device_name` into it. |
| `device_name` | Optional display alias | The rules copy a nonempty `device_name` to `__param_device_name`, falling back to `instance`. The exporter returns that alias in the `device` label. |

Set at least one alias per device. Use 1–64 printable characters and exclude credentials and the SN. Existing targets that set only `instance` keep their labels. If both aliases are blank, the rules omit the name parameter and the exporter defaults to `device="river3"`. An address alone cannot distinguish devices sharing one exporter in the dashboard.

The SN remains visible in the configuration, target page, scrape URL and stored labels. Protect those locations and backups. Exclude request parameters and `Authorization` from proxy logs. In [tests](development/validation.md), Prometheus `/api/v1/status/config` and vmagent `/config` showed inline usernames and masked passwords. Credential files also hid usernames on those pages.

To override the exporter’s API host for a job, place this block alongside `basic_auth`. The mainland China host is already the default.

```yaml
params:
  api_host: ['api-cn.ecoflow.com']
```

The other allowed hosts are `api.ecoflow.com` and `api-e.ecoflow.com`. They expect an email address. Confirm the account region before changing hosts. Device support outside mainland China remains unverified. See [Supported devices](devices.md).

## Exporter settings

**Existing deployments.** Keep your original Compose project name and file options for every command. If HTTPS relies on the override file, use `docker compose -f compose.yaml -f compose.https.yaml` in place of `docker compose`. Using only the base file with `EXPORTER_TLS_ENABLED` unset switches the service back to HTTP.

Use [.env.example](../.env.example) as a reference. Apply changes with `docker compose config --quiet` followed by `docker compose up -d --wait`. The scraper loads its own configuration separately.

| Variable | Default | Use |
|---|---|---|
| `EXPORTER_IMAGE` | `ghcr.io/sqkkyzx/ecoflow-exporter:latest` | Compose image. Pin `ghcr.io/sqkkyzx/ecoflow-exporter:v0.8.0` to match the quick start. |
| `EXPORTER_BIND_IP` | `127.0.0.1` | Host address for the published port. |
| `EXPORTER_LISTEN` | `0.0.0.0` | Listener address. Compose fixes it inside the container. |
| `EXPORTER_PORT` | `9098` | TCP port, 1–65535. Compose uses the same port on both sides. |
| `EXPORTER_TLS_ENABLED` | `false` | Use HTTPS when enabled. Applies to all endpoints. |
| `EXPORTER_TLS_SERVER_NAME` | `ecoflow-exporter` | Name verified by the container health check and default SAN for the certificate generator. |
| `EXPORTER_TLS_CERT_FILE` | `/run/exporter-tls/tls.crt` | PEM certificate chain when HTTPS is enabled. |
| `EXPORTER_TLS_KEY_FILE` | `/run/exporter-tls/tls.key` | Matching unencrypted private key. |
| `EXPORTER_ALLOW_LEGACY_QUERY` | `false` | Temporarily accept URL credentials during migration. Cannot be combined with an authentication header. |
| `ECOFLOW_API_HOST` | `api-cn.ecoflow.com` | Default EcoFlow API host. A job can override it with `api_host`. |
| `ECOFLOW_STALE_SECONDS` | `120` | Maximum age of each reading, 10–3600 seconds. |
| `ECOFLOW_READ_COOLDOWN_SECONDS` | `30` | Minimum delay after each read attempt, 5–3600 seconds. |
| `ECOFLOW_RECONNECT_MIN_SECONDS` | `5` | Initial reconnect delay, 1–3600 seconds. Must be at most the maximum. |
| `ECOFLOW_RECONNECT_MAX_SECONDS` | `300` | Maximum reconnect delay including jitter, 1–86400 seconds. |
| `ECOFLOW_MQTT_CREDENTIAL_TTL_SECONDS` | `86400` | Age at which to refresh MQTT credentials before reconnecting, 0–604800 seconds. Set to `0` to disable age-based refresh. |
| `ECOFLOW_AUTH_RETRY_SECONDS` | `300` | Delay before retrying authentication, 30–86400 seconds. |
| `ECOFLOW_SESSION_TTL_SECONDS` | `300` | Idle session lifetime, 30–86400 seconds. |
| `ECOFLOW_MAX_SESSIONS` | `16` | Maximum concurrent device sessions, 1–1024. |
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING` or `ERROR`. |

- `EXPORTER_IMAGE` and `EXPORTER_BIND_IP` affect Compose only. The supplied [compose.yaml](../compose.yaml) fixes `EXPORTER_LISTEN` and mounts `./secrets/exporter-tls` at `/run/exporter-tls`. To use custom certificate paths, pass both file variables into the exporter and mount the files at those paths. Adding them to `.env` alone has no effect.
- Boolean settings accept `true`, `false`, `1` and `0`. The base Compose file defaults to HTTP. The [HTTPS override](../compose.https.yaml) defaults to HTTPS if the switch is unset. An explicit `false` ignores certificate paths. Outside Compose, setting both file paths with the switch unset enables TLS.
- With the default freshness limit, a reading is still valid at exactly 120 seconds. Missing or stale core readings can trigger a read after subscription. The cooldown applies even if the send fails. A missing or stale AC energy reading never triggers a read.

## Reconnects and MQTT credentials

- **Network failures.** The exporter reuses the login token and MQTT credentials. Retry delays grow exponentially with jitter, within the configured minimum and maximum. The delay resets after 60 seconds of stable subscription.
- **Credential age.** The exporter checks the age of the credentials before reconnecting. Reaching the configured age does not interrupt a healthy connection. The default of 24 hours is a local refresh policy. The broker may reject credentials sooner.
- **Authorization failures.** Even with age-based refresh disabled, MQTT connection rejection codes 134 and 135 trigger a request for new credentials using the existing token, subject to `ECOFLOW_AUTH_RETRY_SECONDS`. If the credential service returns HTTP 401, HTTP 403 or an explicit API rejection, the exporter signs in again after a delay. HTTP 429 leaves the token in place.

## Shared connections and device capacity

Within one exporter process, devices with the same API host, normalized account and exact password share the app login, MQTT credentials and one broker connection. The optional `+86` prefix makes no difference for mainland China accounts. Different jobs can share a connection. Separate exporter replicas log in independently.

In the two-account example, `home-ups` and `desk-ups` share a connection and `office-ups` uses a second one. In the single-account example, all three devices share one connection. Both examples use three device slots. Each SN has its own subscriptions, readings, read cooldown, AC event history and idle timer. Reusing an SN with a different alias changes only the response label.

Keep `ECOFLOW_SESSION_TTL_SECONDS` comfortably above the scrape interval. Stopping scrapes for one device retires its subscriptions when the session is evicted. The connection closes when the last device leaves. Changing a password creates a separate login and needs a free slot for each affected device until the old sessions expire. If the pool is still full after idle eviction, a new target receives HTTP 503 and `session pool full`. Existing devices keep collecting.

When scraping `/metrics`, check `increase(ecoflow_exporter_sessions_rejected_total[5m]) > 0` for capacity failures and `ecoflow_exporter_sessions_evicted_total` for idle evictions. The exporter allows 25 seconds for all sessions to stop. Compose allows 30 seconds.

[Metrics](metrics.md) · [Troubleshooting](troubleshooting.md) · [Migration guide](migration.md)
