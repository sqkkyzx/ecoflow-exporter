# 部署 EcoFlow Exporter

[English](deployment.md) · **简体中文** · [繁體中文](deployment.zh-TW.md) · [返回首页](../README.zh-CN.md)

准备 Docker 和 Compose v2，使用已发布的 Linux AMD64 或 ARM64 镜像。在 [compose.yaml](../compose.yaml) 所在目录执行命令。选择下文的一种协议，把对应配置写入同目录的 `.env`。EcoFlow 账号、密码和设备序列号只需在采集端配置。Shell 中已导出的变量优先于 `.env`。

**已有部署。** 每条命令都要沿用原来的 Compose 项目名和文件参数。若依靠覆盖文件启用 HTTPS，请将命令中的 `docker compose` 替换为 `docker compose -f compose.yaml -f compose.https.yaml`。未设置 `EXPORTER_TLS_ENABLED` 时，单独使用基础文件会使服务切回 HTTP。

## 选择采集端能访问的地址

| vmagent 或 Prometheus 的运行位置 | Docker 端口发布方式 | 抓取目标 |
|---|---|---|
| 直接运行在 Docker 宿主机 | 保留 `EXPORTER_BIND_IP=127.0.0.1` | `127.0.0.1:9098` |
| 同一 Docker 网络中的容器 | 只有该网络需要访问时可省略 `ports` | `ecoflow-exporter:9098` |
| 局域网或 VPN 上的另一台机器 | 将 `EXPORTER_BIND_IP` 设为 Docker 宿主机的局域网或 VPN 地址 | 该地址或对应的 DNS 名，加端口 `9098` |

采集端容器内的 `127.0.0.1` 指向容器自身。Exporter 在**容器内**保持监听 `0.0.0.0`。在宿主机上，`EXPORTER_BIND_IP=0.0.0.0` 会把端口发布到所有 IPv4 接口。请通过防火墙、VPN 访问控制或代理限制访问。Basic Auth 用来传递设备账号凭据，无法限制谁能连接服务。

下文按第一种方式演示。如果修改网络或端口，两个抓取任务和健康检查命令中的连接地址都要相应调整。所有端点共用一种协议，服务不会根据客户端网段切换协议。

## 同宿主机使用 HTTP

**HTTP 会以未加密的方式传输 Basic Auth 凭据。** 请使用回环地址或全程受保护的可信链路。跨主机抓取时建议使用 HTTPS。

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

看到 `ok` 后，按照[抓取配置](configuration.zh-CN.md)添加 HTTP 任务。

## 使用自签证书启用 HTTPS

### 首次生成证书

使用空目录 `secrets/exporter-tls`。Docker 可以在挂载时创建该目录。临时容器需要有写入权限。

```sh
docker run --rm --network none --user 0:0 \
  -v "$PWD/secrets/exporter-tls:/run/exporter-tls" \
  ghcr.io/sqkkyzx/ecoflow-exporter:v0.6.0 \
  --generate-tls --server-name ecoflow-exporter
```

命令会输出 SHA-256 指纹和到期时间，并生成有效期 365 天的证书 `tls.crt` 与私钥 `tls.key`。已有同名文件时会拒绝覆盖。证书的使用者备用名称（SAN）为 `DNS:ecoflow-exporter`。要更换名称，可指定一个 DNS 名或 IP，例如 `--server-name ups.example.internal` 或 `--server-name 192.0.2.10`。容器健康检查和两个抓取任务都要校验该 SAN。只有通用名称（CN）的证书无法通过校验。

生成证书的容器以 root 运行，将新私钥的属主和属组设为 `10001:10001`，权限设为 `0600`。服务以 `10001:10001` 运行，只读挂载证书目录。请确保该用户能进入目录并读取这两个文件。私钥只保留在 exporter 主机上。

### 启用 HTTPS 并校验证书名称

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

curl 连接回环地址，校验的名称是 `ecoflow-exporter`。如果 SAN 使用其他 DNS 名，要同时修改 `--resolve` 和 URL 中的名称。如果 SAN 使用 IP，直接连接该 IP 并去掉 `--resolve`。

### 设置采集端

同宿主机场景下，只将**公开证书**复制到采集端能读取的位置。采集端位于远程主机或容器中时，核对指纹，将公开证书复制或挂载到采集进程能看到的路径。

```sh
sudo install -d -m 0755 /etc/ecoflow-exporter
sudo install -m 0644 secrets/exporter-tls/tls.crt /etc/ecoflow-exporter/ca.crt
```

在私有配置文件中替换下方三个占位符。如果已有 `scrape_configs`，将两个任务合并进去，保留原来的全局配置和远程写入设置。凭据文件和多账号示例见[抓取配置](configuration.zh-CN.md)。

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

校验并重新加载采集配置。先检查 `up{job="ecoflow-exporter"}` 和 `up{job="ecoflow"}`，再等 `probe_success{job="ecoflow"}` 变为 1。前两项表示 HTTP 请求成功，最后一项表示相应设备的电池电量和 AC 状态均有效且未过期。

## 使用受信任 CA 签发的证书

跳过生成步骤。把 PEM 证书链放在 `secrets/exporter-tls/tls.crt`，服务器证书排在最前面。将匹配的未加密私钥放在 `secrets/exporter-tls/tls.key`。按照前文检查权限，将 `EXPORTER_TLS_SERVER_NAME` 和两处 `server_name` 设为证书 SAN 中的名称或 IP。

如果客户端系统已信任签发机构，省略 `--cacert` 和两处 `ca_file`。使用私有 CA 时，让这些选项指向各客户端的 CA 信任证书包。保持证书校验开启。

## 轮换证书

1. 在新目录中准备相同 SAN 的新证书。生成自签证书时，只将生成命令的宿主机挂载路径改为 `$PWD/secrets/exporter-tls-next`，容器内仍使用 `/run/exporter-tls`。
2. 使用自签证书时，先将新旧两张公开证书放入采集端的 PEM 信任证书包，重新加载采集配置。更换 CA 时，同样先让采集端信任新旧两条 CA 链。
3. 将新证书和私钥安装到服务挂载的目录，检查归属和权限，再执行 `docker compose up -d --force-recreate --wait ecoflow-exporter`。请沿用启动 HTTPS 服务时的 Compose 参数。校验新证书并检查两个抓取任务。单文件绑定挂载可能仍指向替换前的旧文件。
4. 确认抓取成功后，从信任证书包中移除旧证书，再次重新加载采集配置。

## 启动或抓取失败时

- 无法加载私钥时，检查路径、证书与私钥是否匹配，以及目录权限。容器不健康时，核对 SAN 和 `EXPORTER_TLS_SERVER_NAME`。
- 容器健康却无法抓取时，在采集端检查 `scheme`、`targets`、`server_name` 及 `ca_file` 的读取权限。请保持证书校验开启。
- `/healthz` 用于确认进程运行状态。在至少一台设备上报有效且未过期的电量和 AC 状态之前，`/readyz` 可能返回 503。单独抓取 `/metrics` 不会启动设备会话。

[故障排查](troubleshooting.zh-CN.md) · [指标参考](metrics.zh-CN.md) · [迁移指南](migration.zh-CN.md)
