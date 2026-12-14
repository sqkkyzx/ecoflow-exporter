# Deploy EcoFlow Exporter

**English** · [简体中文](deployment.zh-CN.md) · [繁體中文](deployment.zh-TW.md) · [Home](../README.md)

Use Docker with Compose v2 and the published Linux AMD64 or ARM64 image. Run commands in the directory containing [compose.yaml](../compose.yaml). Put the settings for **one** of the two protocols below in `.env` next to that file. Keep EcoFlow credentials and device serial numbers in the scraper configuration. Shell variables override `.env`.

**Existing deployments.** Keep your original Compose project name and file options for every command. If HTTPS relies on the override file, use `docker compose -f compose.yaml -f compose.https.yaml` in place of `docker compose`. Using only the base file with `EXPORTER_TLS_ENABLED` unset switches the service back to HTTP.

## Choose the address the scraper can reach

| Where vmagent or Prometheus runs | Docker port publishing | Scrape target |
|---|---|---|
| Directly on the Docker host | Keep `EXPORTER_BIND_IP=127.0.0.1` | `127.0.0.1:9098` |
| In a container on the same Docker network | You can omit `ports` when only that network needs access | `ecoflow-exporter:9098` |
| On another machine over LAN or VPN | Set `EXPORTER_BIND_IP` to the Docker host’s LAN or VPN address | That address or its DNS name with port `9098` |

Inside a scraper container, `127.0.0.1` points back to that container. Keep the exporter listening on `0.0.0.0` **inside** its container. On the host, `EXPORTER_BIND_IP=0.0.0.0` publishes to every IPv4 interface. Restrict access with a firewall, VPN ACL or proxy. Basic Auth passes the device account to EcoFlow and does not limit who can reach the service.

The examples assume the first row. Adapt both scrape jobs and the address in the health check commands if you change the network or port. The service uses one protocol for every endpoint, regardless of the client network.

## HTTP on the same host

**HTTP carries the Basic Auth credentials unencrypted.** Use loopback or a trusted path protected end to end. For a remote scraper, prefer HTTPS.

```dotenv
EXPORTER_IMAGE=ghcr.io/sqkkyzx/ecoflow-exporter:v0.6.0
EXPORTER_BIND_IP=127.0.0.1
EXPORTER_PORT=9098
EXPORTER_TLS_ENABLED=false
```

```sh
docker compose config --quiet
docker compose up -d --wait
docker compose ps
curl -fsS --noproxy '*' http://127.0.0.1:9098/healthz
```

Expect `ok`. Add the HTTP jobs in [Scrape configuration](configuration.md).

## HTTPS with a self-signed certificate

### Generate the certificate once

Use an empty `secrets/exporter-tls` directory. Docker can create it when mounting the volume. The one-off container needs write access to that directory.

```sh
docker run --rm --network none --user 0:0 \
  -v "$PWD/secrets/exporter-tls:/run/exporter-tls" \
  ghcr.io/sqkkyzx/ecoflow-exporter:v0.6.0 \
  --generate-tls --server-name ecoflow-exporter
```

The command prints the SHA-256 fingerprint and expiry date. It creates `tls.crt` and `tls.key` for 365 days and refuses to overwrite either file. The certificate has the subject alternative name (SAN) `DNS:ecoflow-exporter`. To change it, use one DNS name or IP such as `--server-name ups.example.internal` or `--server-name 192.0.2.10`. Match the container health check and both scrape jobs to that SAN. A Common Name alone is insufficient.

The generator runs as root and assigns the new key to `10001:10001` with mode `0600`. The service runs as `10001:10001` and mounts the directory read-only. Ensure it can traverse the directory and read both files. Keep the private key on the exporter host.

### Enable HTTPS and verify the name

```dotenv
EXPORTER_IMAGE=ghcr.io/sqkkyzx/ecoflow-exporter:v0.6.0
EXPORTER_BIND_IP=127.0.0.1
EXPORTER_PORT=9098
EXPORTER_TLS_ENABLED=true
EXPORTER_TLS_SERVER_NAME=ecoflow-exporter
```

```sh
docker compose config --quiet
docker compose up -d --wait
docker compose ps
curl -fsS --noproxy '*' --cacert secrets/exporter-tls/tls.crt \
  --resolve ecoflow-exporter:9098:127.0.0.1 https://ecoflow-exporter:9098/healthz
```

The connection goes to loopback while curl verifies `ecoflow-exporter`. For another DNS SAN, change the name in both `--resolve` and the URL. For an IP SAN, connect to that IP directly without `--resolve`.

### Configure the scraper

For the same-host example, install a copy of the **public certificate only** where the scraper can read it. For a remote or containerized scraper, verify the fingerprint and copy or mount the certificate at the path seen by that process.

```sh
sudo install -d -m 0755 /etc/ecoflow-exporter
sudo install -m 0644 secrets/exporter-tls/tls.crt /etc/ecoflow-exporter/ca.crt
```

Replace all three placeholders in a private configuration file. Merge the jobs into any existing `scrape_configs` and keep your existing global and remote write settings. See [Scrape configuration](configuration.md) for credential files and multiple accounts.

```yaml
scrape_configs:
  - job_name: ecoflow
    scrape_interval: 15s
    scrape_timeout: 5s
    scheme: https
    metrics_path: /probe
    follow_redirects: false
    tls_config:
      ca_file: /etc/ecoflow-exporter/ca.crt
      server_name: ecoflow-exporter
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

  - job_name: ecoflow-exporter
    scrape_interval: 15s
    scrape_timeout: 5s
    scheme: https
    metrics_path: /metrics
    follow_redirects: false
    tls_config:
      ca_file: /etc/ecoflow-exporter/ca.crt
      server_name: ecoflow-exporter
    static_configs:
      - targets: ['127.0.0.1:9098']
```

Validate and reload the scraper. Check `up{job="ecoflow-exporter"}` and `up{job="ecoflow"}`, then wait for `probe_success{job="ecoflow"}` to reach 1. The first two confirm that HTTP requests succeeded. The last checks fresh battery charge and AC status for each device.

## Use a certificate from a trusted CA

Skip generation. Put the PEM chain with the leaf certificate first in `secrets/exporter-tls/tls.crt` and its matching unencrypted key in `secrets/exporter-tls/tls.key`. Check the permissions above. Set `EXPORTER_TLS_SERVER_NAME` and both `server_name` entries to a SAN on that certificate.

For a CA trusted by the client operating system, omit `--cacert` and both `ca_file` entries. For a private CA, point those options at the CA trust bundle on each client. Keep verification enabled.

## Rotate certificates

1. Generate the replacement with the same SAN in a new directory. For a self-signed pair, change only the host side of the generation mount to `$PWD/secrets/exporter-tls-next`. Keep `/run/exporter-tls` inside the container.
2. For self-signed certificates, add both public certificates to the scraper’s PEM trust bundle before switching. Reload the scraper. Follow the same sequence for a CA change using the two CA chains.
3. Install the replacement pair in the service’s mounted directory, check ownership and permissions, then run `docker compose up -d --force-recreate --wait ecoflow-exporter`. Keep the same Compose options you used to start the HTTPS service. Verify the new certificate and both jobs. A single-file bind mount may still point to the old file after replacement.
4. Remove the old certificate from the trust bundle after successful scrapes and reload the scraper.

## If startup or scraping fails

- If the service cannot load the key, check the paths, the matching pair and directory permissions. If the container is unhealthy, check the SAN against `EXPORTER_TLS_SERVER_NAME`.
- If the container is healthy but scraping fails, check `scheme`, `targets`, `server_name` and access to `ca_file` from the scraper. Avoid disabling verification.
- `/healthz` confirms that the process is running. `/readyz` can return 503 until at least one device has fresh charge and AC status. Scraping `/metrics` alone never starts a device session.

[Troubleshooting](troubleshooting.md) · [Metrics](metrics.md) · [Migration guide](migration.md)
