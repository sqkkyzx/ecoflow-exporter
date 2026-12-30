# EcoFlow RIVER 3 UPS Exporter

**English** · [简体中文](README.zh-CN.md) · [繁體中文](README.zh-TW.md)

[![Release](https://img.shields.io/github/v/release/sqkkyzx/ecoflow-exporter)](https://github.com/sqkkyzx/ecoflow-exporter/releases)
[![Build](https://github.com/sqkkyzx/ecoflow-exporter/actions/workflows/publish-container.yml/badge.svg?branch=main)](https://github.com/sqkkyzx/ecoflow-exporter/actions/workflows/publish-container.yml)
[![GHCR](https://img.shields.io/badge/ghcr.io-amd64%20%7C%20arm64-2496ed)](https://github.com/sqkkyzx/ecoflow-exporter/pkgs/container/ecoflow-exporter)
[![Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE)

Monitor **battery charge, AC input status, power and cumulative AC output energy** with Prometheus or vmagent. The exporter connects to EcoFlow’s cloud independently of the phone app. Even a brief interruption between scrapes can be counted and timed when the device reports both transitions without a gap.

[Quick start](#quick-start) · [Device support](docs/devices.md) · [Metrics](docs/metrics.md) · [Troubleshooting](docs/troubleshooting.md)

[![Grafana example with synthetic data showing an 18-minute AC interruption while collection stays healthy](docs/assets/grafana-overview.png)](docs/assets/grafana.png)

*In this Grafana example, AC input drops out for 18 minutes while MQTT and HTTP stay healthy. All readings are synthetic. [View the v0.5.0 dashboard](docs/assets/grafana.png)*

## Will it work with my device?

| Device | Support in v0.8.0 |
|---|---|
| RIVER 3 UPS (`R655`) and RIVER 3 (`R651`), mainland China | [Hardware tests](docs/development/validation.md) confirmed battery charge, the native AC input flag, power and cumulative AC output energy |
| RIVER 3 (`R654`) | Experimental, pending hardware tests |
| RIVER 3 Plus (`R631`), DELTA 2 (`R331`), RIVER 2 Pro (`R62`) | Model identification only. No live readings or on-demand reads |
| Other serial number prefixes | No live readings. See [device compatibility](docs/devices.md) |

**v0.8.0** adds [50 optional readings](docs/metrics.md) to the eight in v0.7.0, including battery cycles (`ecoflow_battery_cycles`), current and cell voltage spread. In a six-minute test, two R655 units each reported 55 distinct readings and one R651 reported 58. Individual scrapes may contain fewer readings.

**Upgrading from v0.4.0?** Check your SN prefix before [upgrading](docs/migration.md). Other regions and firmware remain unverified.

This unofficial, read-only exporter uses the EcoFlow app’s private cloud service. Your device needs Wi-Fi and internet access. No developer API key is required. Check that the device appears online in the app. After setup, close the app and verify that readings keep arriving.

## Quick start

This example uses Docker Compose v2 with Prometheus or vmagent running directly on the Docker host. If you use vmagent, you also need a remote storage backend you can query. **HTTP sends Basic Auth credentials without encryption.** The example publishes the port on loopback only. For a scraper in a container or on another host, start with [networking and HTTPS](docs/deployment.md).

### 1. Start the exporter

Run these commands in an empty directory to use the v0.8.0 Compose file and image. Keep your account, password and device serial number (SN) out of the exporter’s `.env`. To test the source, [build locally](CONTRIBUTING.md#test-a-local-build).

```sh
curl -fsSLo compose.yaml https://raw.githubusercontent.com/sqkkyzx/ecoflow-exporter/v0.8.0/compose.yaml
cat > .env <<'EOF'
EXPORTER_IMAGE=ghcr.io/sqkkyzx/ecoflow-exporter:v0.8.0
EXPORTER_BIND_IP=127.0.0.1
EXPORTER_PORT=9098
EXPORTER_TLS_ENABLED=false
EOF
docker compose config --quiet
docker compose up -d --wait
curl -fsS --noproxy '*' http://127.0.0.1:9098/healthz
```

An `ok` response means the process is running. The first `/probe` scrape starts the cloud login. Within one exporter process, devices using the same API host, account and password share that login and one MQTT connection. Each device has its own subscriptions, readings and AC event history.

### 2. Add one device

In the scraper’s private configuration, replace the three placeholders with your **mainland China phone number, EcoFlow app password and full device SN**. An SMS code will not work. If you already have `scrape_configs`, append only the job and keep your existing settings.

```yaml
scrape_configs:
  - job_name: ecoflow
    scrape_interval: 15s
    scrape_timeout: 5s
    scheme: http
    metrics_path: /probe
    follow_redirects: false
    basic_auth:
      username: 'YOUR_CN_PHONE_NUMBER'
      password: 'YOUR_ECOFLOW_APP_PASSWORD'
    static_configs:
      - targets: ['127.0.0.1:9098']
        labels:
          sn: 'YOUR_DEVICE_SN'
          instance: home-ups
    relabel_configs:
      - source_labels: [sn]
        target_label: __param_sn
      - source_labels: [instance]
        target_label: __param_device_name
```

Save and reload the scraper configuration. Give each device a unique `instance` alias. Restrict access to scrape URLs, target pages and metric labels, which expose the SN. Keep real credentials out of version control. [Credential files, multiple devices and accounts](docs/configuration.md)

### 3. Verify the readings

Login, subscription and the first device reports can take a few minutes. Run these queries in Prometheus or VictoriaMetrics.

| Query | Expected result |
|---|---|
| `up{job="ecoflow",instance="home-ups"}` | `1` means the scrape succeeded |
| `ecoflow_device_info{job="ecoflow",instance="home-ups"}` | Check the model and identification source. This can appear before login. |
| `probe_success{job="ecoflow",instance="home-ups"}` | `1` means both battery charge and AC status are fresh |
| `ecoflow_battery_soc_percent{job="ecoflow",instance="home-ups"}` | Remaining charge as a percentage. `0` is valid |
| `ecoflow_ac_connected{job="ecoflow",instance="home-ups"}` | `1` for connected, `0` for disconnected. A missing value means unknown |

**Scrape succeeds but battery charge is missing?** Query `ecoflow_collection_state{job="ecoflow",instance="home-ups"}` and use the `state` label to [diagnose login, subscription or stale data](docs/troubleshooting.md).

`/probe` reports on one device. `/metrics` exposes the exporter version and session pool statistics. `/healthz` checks the process. `/readyz` returns 200 when at least one device is ready. Check `probe_success` for each device.

## Reading power and energy

- **Power (W)** is the current rate of input or output. Query `ecoflow_ac_input_power_watts` and `ecoflow_ac_output_power_watts`.
- **Energy (kWh)** is available as the device’s latest cumulative AC output reading. Run `ecoflow_ac_output_energy_wh{job="ecoflow",instance="home-ups"} / 1000` as an instant query. The reading may decrease. Its starting point and reset behavior are unknown, so this value alone cannot tell you today’s consumption, grid cost or UPS losses.

AC status comes from the device’s connection flag. A reading of `0 W`, missing data and MQTT disconnects cannot establish a mains outage. Events that the cloud never delivers cannot be recovered. Compare the flag with actual mains power on your device before relying on alerts.

## Dashboard and alerts

- Import the [v0.8.0 dashboard JSON](https://raw.githubusercontent.com/sqkkyzx/ecoflow-exporter/v0.8.0/examples/grafana.json) in Grafana, select the Prometheus-compatible data source holding these metrics, then select `ecoflow` and `home-ups`. [Import guide in Traditional Chinese](examples/GRAFANA.md)
- [Eight alert rules](examples/ALERTS.md) cover AC interruptions, low battery and collection failures. Adjust the device aliases in the [rules file](examples/vmalert.yml) and configure notification routing.

Both integrations are optional. The exporter does not install dashboards, load rules or send notifications.

## More guides

| Task | Guides |
|---|---|
| Deploy and maintain | [Networking and HTTPS](docs/deployment.md) · [Scrape settings and environment variables](docs/configuration.md) · [Upgrades](docs/migration.md) |
| Understand device data | [Compatibility and model identification](docs/devices.md) · [Metrics and queries](docs/metrics.md) · [Troubleshooting](docs/troubleshooting.md) |
| Check a device locally | [Optional Mac probe (Traditional Chinese)](probe/ecoflow-wifi-cloud-probe/README.md) |

[Changelog](CHANGELOG.md) · [Contributing](CONTRIBUTING.md) · [License](LICENSE) · [Third-party notices](NOTICE) · [Schema license](vendor/LICENSE)
