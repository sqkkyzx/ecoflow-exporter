# 配置 vmagent 或 Prometheus

[English](configuration.md) · **简体中文** · [繁體中文](configuration.zh-TW.md) · [返回首页](../README.zh-CN.md)

每个 EcoFlow 账号使用一个 `/probe` 抓取任务。同一任务中的设备共用账号和密码，各自使用独立的序列号（SN）与别名。可单独抓取 `/metrics` 获取服务信息，无需提供 EcoFlow 凭据。

请先核对[设备支持表](devices.zh-CN.md)。v0.8.0 支持 `R655`、`R651` 和试验性的 `R654`。三者使用相同的抓取配置。请通过 `probe_success` 确认电量和 AC 状态是否都有效且未过期。

## 准备凭据

将 [vmagent.yml](../vmagent.yml) 复制到仓库外的私有目录再编辑。账号和 App 密码保存在采集端。Exporter 只在会话内存中保留重连所需的凭据，不写入磁盘。

中国区账号使用 11 位手机号，可带 `+86` 前缀。使用完整的 App 密码，保留其中的冒号。短信验证码无法代替密码。每个设备抓取任务从以下两种方式中选择一种。

**凭据文件。** 让采集进程能读取每个文件。每个文件只写一行 UTF-8 文本，内容两端不加引号。采集端以容器运行时，将文件只读挂载到采集端容器中。

```yaml
basic_auth:
  username_file: /run/secrets/ecoflow/home.username
  password_file: /run/secrets/ecoflow/home.password
```

**直接填写。** 替换占位符并保留单引号。内容中的单引号要写成两个单引号（`''`）。如果密码首尾含空格，建议用这种写法，避免采集端读取文件时去掉空格。

```yaml
basic_auth:
  username: 'YOUR_CN_PHONE_NUMBER'
  password: 'YOUR_ECOFLOW_APP_PASSWORD'
```

`username` 和 `username_file` 二选一，`password` 和 `password_file` 二选一。Basic Auth 在 `Authorization` 请求头中传递凭据，HTTP 不会对凭据加密。完整 HTTPS 示例见[部署与 TLS](deployment.zh-CN.md)。

## 两个账号、三台设备

本例假设 vmagent 或 Prometheus 直接运行在 Docker 宿主机。准备四个凭据文件，替换三个 SN 占位符，按需保留相应任务和设备。如果已有配置，把任务合并到 `scrape_configs`，保留现有全局配置和远程写入设置。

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

同一账号添加设备时，在原任务内增加一组完整的 `targets` 和 `labels`。添加另一个账号时，复制设备抓取任务，使用独立的 `job_name` 和凭据，并相应调整告警与仪表板的任务筛选条件。如果只需监控 exporter 服务，保留最后一个任务即可。它只采集会话统计和版本信息，不会触发 EcoFlow 登录。

## 一个账号、三台设备

只保留上面的 `ecoflow` 任务，将其中的 `static_configs` 替换为以下内容，保留完整的 `relabel_configs`。三台设备共用一个 exporter 地址，每台填写不同的 SN 和别名。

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

查询 `up{job="ecoflow"}`，确认能看到三个不同的 `instance` 值。[仪表板](../examples/GRAFANA.md)和[告警](../examples/ALERTS.md)使用这些别名。请在目标消失告警规则中逐台列出预期别名。

## 目标标签与区域

| 设置 | 填写内容 | 作用 |
|---|---|---|
| `targets` | 采集端能访问的 exporter 地址 | 在同一 Docker 网络中使用 `ecoflow-exporter:9098`。`scheme` 要与服务协议一致。 |
| `sn` | 完整设备序列号，8–40 位英文字母或数字 | 采集端将其复制到 `__param_sn` 并保留原始 `sn` 标签。Exporter 响应中不含 SN。 |
| `instance` | 任务内唯一的目标别名 | 保留非空的 `instance`，为空时用 `device_name` 补上。 |
| `device_name` | 可选的显示别名 | 优先将非空的 `device_name` 复制到 `__param_device_name`，否则使用 `instance`。Exporter 用 `device` 标签返回该别名。 |

每台设备至少填写一个别名，使用 1–64 个可显示字符，避开账号、密码和 SN。原来只填写 `instance` 的目标可以沿用原配置。两个别名都为空时，上述规则会省略名称参数，exporter 默认返回 `device="river3"`。多台设备共用同一地址时，仪表板无法仅凭地址区分设备。

SN 仍会出现在配置、目标页、抓取 URL 和存储的标签中。请限制对这些位置及备份的访问。代理日志应排除请求参数和 `Authorization`。[实测](development/validation.md)中，Prometheus 的 `/api/v1/status/config` 和 vmagent 的 `/config` 会显示直接填写的用户名并遮蔽密码。使用凭据文件后，这些页面也会隐藏用户名。

如需为某个任务覆盖 exporter 的 API 主机，在该任务的 `basic_auth` 同级添加以下配置。中国区默认已使用此主机。

```yaml
params:
  api_host: ['api-cn.ecoflow.com']
```

另外两个允许的主机为 `api.ecoflow.com` 和 `api-e.ecoflow.com`，账号需使用电子邮箱。切换前请先确认账号区域。中国大陆以外区域的设备兼容性尚未验证，详见[支持的设备](devices.zh-CN.md)。

## Exporter 环境变量

**已有部署。** 每条命令都要沿用原来的 Compose 项目名和文件参数。若依靠覆盖文件启用 HTTPS，请将命令中的 `docker compose` 替换为 `docker compose -f compose.yaml -f compose.https.yaml`。未设置 `EXPORTER_TLS_ENABLED` 时，单独使用基础文件会使服务切回 HTTP。

参考 [.env.example](../.env.example) 修改配置。执行 `docker compose config --quiet` 检查后，运行 `docker compose up -d --wait` 使改动生效。采集端的配置需要单独加载。

| 变量 | 默认值 | 用途 |
|---|---|---|
| `EXPORTER_IMAGE` | `ghcr.io/sqkkyzx/ecoflow-exporter:latest` | Compose 镜像。快速开始示例固定使用 `ghcr.io/sqkkyzx/ecoflow-exporter:v0.8.0`。 |
| `EXPORTER_BIND_IP` | `127.0.0.1` | 宿主机发布端口的地址。 |
| `EXPORTER_LISTEN` | `0.0.0.0` | 服务监听地址。Compose 固定了容器内的监听地址。 |
| `EXPORTER_PORT` | `9098` | TCP 端口，1–65535。Compose 在宿主机和容器内使用相同端口。 |
| `EXPORTER_TLS_ENABLED` | `false` | 启用后所有端点都使用 HTTPS。 |
| `EXPORTER_TLS_SERVER_NAME` | `ecoflow-exporter` | 容器健康检查校验的名称，也是证书生成工具默认使用的 SAN。 |
| `EXPORTER_TLS_CERT_FILE` | `/run/exporter-tls/tls.crt` | 启用 HTTPS 时使用的 PEM 证书链。 |
| `EXPORTER_TLS_KEY_FILE` | `/run/exporter-tls/tls.key` | 与证书匹配的未加密私钥。 |
| `EXPORTER_ALLOW_LEGACY_QUERY` | `false` | 迁移期间临时允许 URL 凭据。不可与认证请求头混用。 |
| `ECOFLOW_API_HOST` | `api-cn.ecoflow.com` | 默认 EcoFlow API 主机。可在抓取任务中用 `api_host` 覆盖。 |
| `ECOFLOW_STALE_SECONDS` | `120` | 单个读数的最大有效时长，10–3600 秒。 |
| `ECOFLOW_READ_COOLDOWN_SECONDS` | `30` | 每次尝试补读后的最短等待时间，5–3600 秒。 |
| `ECOFLOW_RECONNECT_MIN_SECONDS` | `5` | 初始重连等待时间，1–3600 秒，不能超过上限。 |
| `ECOFLOW_RECONNECT_MAX_SECONDS` | `300` | 含随机抖动的重连等待上限，1–86400 秒。 |
| `ECOFLOW_MQTT_CREDENTIAL_TTL_SECONDS` | `86400` | MQTT 凭据缓存时长，0–604800 秒。仅在重连前检查，`0` 关闭按时长刷新。 |
| `ECOFLOW_AUTH_RETRY_SECONDS` | `300` | 认证失败后的重试等待时间，30–86400 秒。 |
| `ECOFLOW_SESSION_TTL_SECONDS` | `300` | 空闲会话保留时间，30–86400 秒。 |
| `ECOFLOW_MAX_SESSIONS` | `16` | 并发设备会话上限，1–1024。 |
| `LOG_LEVEL` | `INFO` | `DEBUG`、`INFO`、`WARNING` 或 `ERROR`。 |

- `EXPORTER_IMAGE` 和 `EXPORTER_BIND_IP` 仅用于 Compose。随附的 [compose.yaml](../compose.yaml) 固定了 `EXPORTER_LISTEN`，并将 `./secrets/exporter-tls` 挂载到 `/run/exporter-tls`。若要自定义证书路径，需要将两个路径变量传入 exporter，并把文件挂载到对应位置。只修改 `.env` 中的路径不会生效。
- 布尔设置支持 `true`、`false`、`1` 和 `0`。基础 Compose 文件默认使用 HTTP。未设置开关时，[HTTPS 覆盖文件](../compose.https.yaml) 默认启用 HTTPS。显式设为 `false` 时会忽略证书路径。脱离 Compose 运行时，如果没有设置开关，同时指定两个文件路径即可启用 TLS。
- 默认情况下，读数在恰好 120 秒时仍有效。订阅成功后，核心读数缺失或过期可能触发补读。即使发送失败，也要等待冷却时间结束。AC 输出累计电量缺失或过期不会触发补读。

## 重连和 MQTT 凭据

- **网络故障。** Exporter 复用登录令牌和 MQTT 凭据。重试等待时间按指数增长，加入随机抖动后仍在设定的上下限内。订阅稳定 60 秒后，等待时间恢复初始值。
- **凭据使用时长。** 重连前，若距上次获取凭据已达到设定时长，exporter 会先刷新凭据。正常连接不会因此中断。默认 24 小时是本地刷新策略，服务器可能提前拒绝凭据。
- **授权失败。** 即使关闭按时长刷新，MQTT 连接被拒且返回码为 134 或 135 时，exporter 仍会用已有令牌重新获取凭据，刷新频率受 `ECOFLOW_AUTH_RETRY_SECONDS` 限制。若获取凭据时收到 HTTP 401、403 或 API 明确拒绝，exporter 会等待后重新登录。HTTP 429 会保留令牌。

## 共享连接和设备容量

同一 exporter 进程内，API 主机、规范化后的账号和密码（含前后空格）均相同的设备共用 App 登录、MQTT 凭据和一条 MQTT 连接。中国区手机号有无 `+86` 前缀均可。不同抓取任务也能共享连接。多个 exporter 副本各自登录。

在两个账号的示例中，`home-ups` 和 `desk-ups` 共用一条连接，`office-ups` 使用另一条连接。在单账号示例中，三台设备共用一条连接。两个示例均占用三个设备名额。每个 SN 的订阅、读数、补读冷却时间、AC 事件历史和空闲时间分别维护。同一设备改用其他别名抓取时，只有响应中的标签会变化。

`ECOFLOW_SESSION_TTL_SECONDS` 应明显长于抓取间隔。停止抓取单台设备后，空闲回收时会取消该设备的订阅。最后一台设备回收后才关闭共享连接。更换密码会另行登录，在旧会话过期前，每台受影响的设备都需要一个额外名额。若回收空闲会话后容量仍满，新目标会收到 HTTP 503 和 `session pool full`。现有设备继续采集。

抓取 `/metrics` 后，可用 `increase(ecoflow_exporter_sessions_rejected_total[5m]) > 0` 检查是否因容量不足拒绝过请求，用 `ecoflow_exporter_sessions_evicted_total` 查看空闲会话回收次数。所有会话共用 25 秒的关闭时间，Compose 预留 30 秒。

[指标参考](metrics.zh-CN.md) · [故障排查](troubleshooting.zh-CN.md) · [迁移指南](migration.zh-CN.md)
