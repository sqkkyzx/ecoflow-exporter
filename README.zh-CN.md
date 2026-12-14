# EcoFlow RIVER 3 UPS Exporter

[English](README.md) · **简体中文** · [繁體中文](README.zh-TW.md)

通过 EcoFlow App 的云端 MQTT 获取电量、交流电（AC）接入状态和功率，并在 `9098` 端口以 Prometheus 格式输出指标。配合 vmagent 或 Prometheus 持续监控，即使手机 App 已退出，也可以接收低电量和 AC 状态告警。

主要验证机型为中国区 **睿 RIVER 3 UPS（R655）**。R654 可尝试使用相同的协议定义，其他机型、地区和固件尚未验证。这是一款非官方的只读工具，依赖设备的 Wi-Fi 连接、互联网和 App 私有接口。

```text
RIVER 3 UPS → EcoFlow 云端 MQTT → exporter :9098/probe ← vmagent → VictoriaMetrics
                                                                  ↓
                                                         vmalert / Grafana
```

**v0.4.0 新增 [AC 输出累计电量](#ac-输出累计电量)。** 这项读数显示设备向 AC 负载提供的电量。从 v0.3.0 升级时可沿用现有抓取配置、标签和告警规则。

**采集诊断。** 如果 `/probe` 返回 HTTP 200 却没有电池电量数据，先查看 [`ecoflow_collection_state`](#采集诊断)。它能区分正在登录、订阅被拒、等待设备上报和核心字段已过期等状态。

**短暂的 AC 中断。** 即使每 15 秒抓取一次，且前后两次都显示 AC 已接入，只要期间收到连续有效的 `1 → 0 → 1`，下次抓取时就能看到一次断开、一次恢复，以及最近一次中断的时长。可选用 [8 条告警规则](examples/ALERTS.md) 和 [Grafana 仪表盘](examples/GRAFANA.md)。

**监测范围**　Exporter 记录设备上报的原生 AC 接入标志。云端未送达的变化无法还原，网络中断或设备失联时还需查看采集告警。该标志与实际市电状态的对应关系仍需实机验证，详见[验证记录](VALIDATION.md)。

## 1. 选择 HTTP 或 HTTPS

**自 v0.2.0 起支持 Basic Auth 和原生 HTTPS。** `/probe` 通过 `Authorization` 请求头接收 EcoFlow 账号和密码，默认拒绝在 URL 中传递账号和密码。v0.1.1 不支持这一格式。以下两种方式都使用已发布的 `v0.4.0` 镜像，支持 Linux AMD64 和 ARM64。请在包含 [compose.yaml](compose.yaml) 的目录中选择一种方式部署。如需持久化，将 `EXPORTER_IMAGE` 和 `EXPORTER_TLS_ENABLED` 的值写入 `.env`。

[Compose](compose.yaml) 默认使用 HTTP。在 `.env` 中设置 `EXPORTER_TLS_ENABLED=false` 可完全关闭 TLS，设为 `true` 则在同一端口启用 HTTPS。修改后执行 `docker compose up -d` 重建服务。Exporter 不会根据来源地址或网段自动选择协议。**HTTP 不会加密 Basic Auth 传递的账号和密码。** 使用 VPN 时，请确认整个抓取链路都受到保护。

### HTTP 部署

在项目根目录执行以下命令。如需自定义端口或绑定地址，可在部署目录的 `.env` 中配置，参见 [.env.example](.env.example)。该文件无需填写 EcoFlow 账号、密码或 SN。

```sh
export EXPORTER_IMAGE=ghcr.io/sqkkyzx/ecoflow-exporter:v0.4.0
export EXPORTER_TLS_ENABLED=false
docker compose config --quiet
docker compose up -d --wait
docker compose ps
curl -fsS http://127.0.0.1:9098/healthz
```

| 采集端所在位置 | 宿主机端口映射与抓取地址 |
|---|---|
| 直接运行在宿主机上 | 默认 `EXPORTER_BIND_IP=127.0.0.1`，抓取 `127.0.0.1:9098` |
| 与 exporter 共用 Docker 网络 | 直接抓取 `ecoflow-exporter:9098`，无需对外开放端口 |
| 其他主机、局域网或 VPN | 将 `EXPORTER_BIND_IP` 设为宿主机实际使用的网卡 IP，抓取该 IP 或对应的 DNS 名称。检查服务时也使用这个地址 |

`EXPORTER_BIND_IP` 只控制 Docker 在宿主机上绑定端口的地址，无法限制请求来源。设为 `0.0.0.0` 会在所有 IPv4 接口上开放端口。请自行配置防火墙、VPN ACL 或代理访问规则。容器内的 `EXPORTER_LISTEN` 和宿主机端口映射需分别配置。

### 直连 HTTPS，支持自签名证书

Exporter 在 `9098` 端口直接提供 HTTPS，无需反向代理。`/probe`、`/metrics` 和健康检查共用这项配置。采集端自行决定是否验证服务器身份，exporter 不会读写采集端配置。跳过验证后将无法确认服务器身份。

**用一条 Docker 命令生成自签名证书。** 如果已有 PEM 格式的证书链（服务器证书在前）及对应的无密码私钥，可直接放到以下位置，跳过生成步骤。

```sh
docker run --rm --network none --user 0:0 -v "$PWD/secrets/exporter-tls:/run/exporter-tls" ghcr.io/sqkkyzx/ecoflow-exporter:v0.4.0 --generate-tls
```

[证书生成工具](scripts/generate_tls.py) 会创建 `secrets/exporter-tls/tls.crt` 和 `tls.key`，并输出 SHA-256 指纹和到期日期。默认证书的 SAN 为 `DNS:ecoflow-exporter`，有效期为 365 天，私钥权限为 `0600`。工具不会覆盖已有文件，容器重启时也不会重新生成证书。首次生成时可用 `--server-name ups.example.internal` 或 `--server-name 192.0.2.10` 指定一个 DNS 名称或 IP。

一次性容器以 root 身份将文件写入新挂载的目录，仅将新私钥的所有者和所属组设为 `10001:10001`，完成后退出。正式服务以 `10001:10001` 身份运行，并以只读方式挂载该目录。如果自行准备文件或在宿主机上执行 `python3 scripts/generate_tls.py`，请确认该用户能进入目录并读取证书和私钥，避免向其他用户开放私钥的读取权限。

**启动并验证。** 以下命令使用默认名称、地址和端口。如果修改了 SAN，请同步设置 `EXPORTER_TLS_SERVER_NAME` 供容器健康检查使用。

```sh
export EXPORTER_IMAGE=ghcr.io/sqkkyzx/ecoflow-exporter:v0.4.0
export EXPORTER_TLS_ENABLED=true
docker compose config --quiet
docker compose up -d --wait
curl -fsS --noproxy '*' --cacert secrets/exporter-tls/tls.crt \
  --resolve ecoflow-exporter:9098:127.0.0.1 https://ecoflow-exporter:9098/healthz
```

`EXPORTER_TLS_ENABLED=true` 时，默认读取 `/run/exporter-tls/tls.crt` 和 `/run/exporter-tls/tls.key`。直接用 Python 或 `docker run` 启动时，可同时指定 `EXPORTER_TLS_CERT_FILE` 和 `EXPORTER_TLS_KEY_FILE` 来更改路径。启用 TLS 后，文件缺失、证书与私钥不匹配或文件不可读都会导致启动失败。设为 `false` 时忽略证书路径。未设置开关时，直接提供一对路径仍会启用 TLS。为兼容旧版，[Compose 覆盖文件](compose.https.yaml) 在未指定开关时默认启用 TLS。

**兼容性**　已验证 Prometheus 和 vmagent 原生支持 HTTP、严格验证证书的 HTTPS 和跳过验证的 HTTPS 三种模式，详见[验证记录](VALIDATION.md)。验证自签名证书时只需分发公开证书 `tls.crt`，私钥 `tls.key` 仅保留在 exporter 主机上。

**更换证书**　到期前沿用原有 SAN 生成新证书和私钥。使用 Docker 时，将上方挂载的宿主机目录改为 `$PWD/secrets/exporter-tls-next`，容器内路径保持为 `/run/exporter-tls`。直接运行 Python 时使用 `--output-dir secrets/exporter-tls-next`。先将新旧两张公开证书合并到采集端的 `ca_file` 并重新加载配置，再更换服务器证书和私钥、检查权限并重建 exporter 容器。确认抓取成功后，从采集端移除旧证书并重新加载配置。如果使用单文件绑定挂载，请在更换文件后确认容器内也已读取到新内容。

## 2. 在 vmagent 或 Prometheus 中配置设备

**每个账号配置一个 job，同一账号下的多台设备共用 Basic Auth。** `username` 只填 EcoFlow 账号，中国区填写手机号。`password` 填 App 密码，允许包含冒号，不能用短信验证码代替。两者都可以直接写入 YAML，也可以从文件读取。每台设备的完整 SN 单独填在 `labels.sn` 中，`instance` 填便于识别的别名。

请先将 [vmagent.yml](vmagent.yml) 复制到仓库外的私有配置目录，再填写真实信息。限制配置文件、备份和采集端管理页面的访问权限。建议在 YAML 中用单引号括起这两个值，内容中的单引号写成两个连续的单引号 `''`。

**信息可见范围**　SN 会出现在配置、抓取 URL、目标页面和入库后的指标标签中，代理访问日志也可能记录 SN。实测使用明文配置时，Prometheus 的 `/api/v1/status/config` 和 vmagent 的 `/config` 会显示账号并隐藏密码。使用凭据文件可在这两个页面隐藏账号，SN 仍然可见。

将下面的 job 合并到现有的 `scrape_configs` 中，保留原有的 remote write 配置。示例在共享 Docker 网络中使用 HTTP。请根据部署情况修改 `targets` 并确认协议与 exporter 一致。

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

如果改用文件，只需将上面整个 `basic_auth` 配置块替换为以下内容，其他配置保持不变。

```yaml
basic_auth:
  username_file: /run/secrets/ecoflow/home-ups.username
  password_file: /run/secrets/ecoflow/home-ups.password
```

两个文件分别存放账号和 App 密码，均使用 UTF-8 编码，内容各占一行，不加引号。路径以采集进程能访问的位置为准，无需将文件挂载给 exporter。`username` 和 `username_file` 互斥，`password` 和 `password_file` 也互斥。如果密码首尾包含空白字符，建议使用带引号的明文配置，避免采集端读取文件时去掉这些字符。

- 采集端将 `sn` 复制到 `__param_sn`，将 `instance` 复制到 `__param_device_name`。示例请求为 `/probe?device_name=home-ups&sn=YOUR_DEVICE_SN`。Exporter 通过 `device` 返回别名，采集端保留 `sn` 和 `instance` 标签。直接读取 `/probe` 的原始响应不含 SN。
- 同一账号下新增设备时，在 `static_configs` 中增加一组 `targets` 和 `labels`，填入该设备的 `sn` 和 `instance`。不同账号请分别配置 job。可用 `params.api_host` 覆盖默认的中国区 API 主机。
- Basic Auth 在这里用于传递设备登录信息。Exporter 无需配置设备密码或账号列表，运行时会在会话内存中保留重连所需的登录信息。HTTP 200 只表示收到了可处理的请求，云端登录结果请查看 `ecoflow_login_success`。该接口不提供独立的访问控制，请限制请求来源，并确保代理不记录 `Authorization`。
- 请使用 `follow_redirects: false`。另用一个不带凭据的 job 抓取 `/metrics`，获取版本与会话池统计信息。[Prometheus HTTP 配置](https://prometheus.io/docs/prometheus/latest/configuration/configuration/#http_config) · [vmagent 文档](https://docs.victoriametrics.com/victoriametrics/vmagent/)

### 从 v0.1.1 迁移

1. 将 `account` 和 `password` 从设备标签移至 job 的 `basic_auth`，删除 `__param_account` 和 `__param_password` 规则。保留将 `sn` 复制到 `__param_sn` 的规则，并从旧版 `labeldrop` 中移除 `sn`。移除用 SN 覆盖 `instance` 的旧规则，按上例改用 `instance` 保存别名，依赖序列号的仪表盘和告警改用 `sn`。跨主机部署时须显式指定可访问的宿主机地址。
2. 可以同时切换两端，也可以临时设置 `EXPORTER_ALLOW_LEGACY_QUERY=true`，先更新 `compose.yaml` 或直接将此配置传给容器，再升级 exporter。旧版 Compose 文件不会传入 `.env` 中的新开关。这个开关仅允许使用旧版 URL 凭据，与选择 HTTP 还是 HTTPS 无关。旧 URL 仍可能出现在目标页面或日志中。
3. 重新加载采集配置。在目标页面确认 URL 中包含 `sn`，且不含账号和密码。检查 `up` 和 `probe_success` 后关闭兼容开关并重建 exporter 容器。历史标签和访问日志不会自动清除。

## 3. 检查数据和告警

首次抓取时可能已返回 HTTP 200，但 MQTT 仍在登录或订阅。等待几轮抓取后，在 VictoriaMetrics 或 Prometheus 中按设备执行以下查询。

| 查询 | 结果解读 |
|---|---|
| `up{job="ecoflow"}` | 1 表示抓取成功。0 表示抓取失败，先检查网络、端口和参数 |
| `probe_success{job="ecoflow"}` | 1 表示已连接并完成订阅，且电量和 AC 标志均有效、未过期 |
| `ecoflow_battery_soc_percent{job="ecoflow",sn="YOUR_DEVICE_SN"}` | 按完整 SN 查询单台设备的电量 |
| `ecoflow_battery_soc_percent{job="ecoflow"} < 30` | 电量低于 30%，示例规则在电量低于 10% 时提高告警级别 |
| `ecoflow_ac_connected{job="ecoflow"} == 0` | 设备原生 AC 接入标志为 0。正式启用告警前，请用实机核对该标志与市电状态的对应关系 |
| `increase(ecoflow_ac_outages_total{job="ecoflow"}[2m]) > 0` | 最近两分钟内观察到 AC 断开，需要有足够的抓取样本 |
| `ecoflow_metric_available{job="ecoflow",metric="ac_connected"} == 0` | AC 数据未知或已过期，应单独告警 |
| `absent_over_time(up{job="ecoflow",instance="home-ups"}[5m])` | 指定目标已有 5 分钟没有抓取状态。请将 `home-ups` 替换为实际别名 |

### 可选告警和仪表盘

- [告警规则](examples/vmalert.yml) 涵盖 AC 未接入、短暂中断、两级低电量、MQTT 失联、数据缺失或过期、抓取失败和目标消失。默认抓取和评估间隔均为 15 秒。请先按[告警说明](examples/ALERTS.md) 核对设备别名，目标消失规则默认检查 `home-ups`。
- [Grafana 仪表盘](examples/grafana.json) 可按设备查看电池电量、功率、AC 输出累计电量、AC 事件和采集状态。详见[导入说明](examples/GRAFANA.md)。
- 两份示例均独立于 exporter。部署 exporter 不会安装规则、修改仪表盘或推送通知。

### AC 事件的计算方式

| 指标 | 更新时间 |
|---|---|
| `ecoflow_ac_outages_total` | 有效标志从 1 变为 0 时累计加 1 |
| `ecoflow_ac_restores_total` | 有效标志从 0 变为 1 时累计加 1 |
| `ecoflow_ac_last_outage_timestamp_seconds` | 本机最近一次收到 AC 断开状态的时间，单位为 Unix 秒 |
| `ecoflow_ac_last_restore_timestamp_seconds` | 本机最近一次收到 AC 恢复状态的时间，单位为 Unix 秒 |
| `ecoflow_ac_last_outage_duration_seconds` | 最近一次中断从断开到恢复的时长，单位为秒。仅在断开和恢复能完整配对时提供 |

首次有效读数只用于建立基准。如果启动时 AC 已断开，`ecoflow_ac_connected` 仍为 0。恢复时会记录一次恢复，但由于缺少起始时间，不输出中断时长。重复上报相同标志可以维持读数的连续性，缓存、回复和其他字段的更新不会延长 AC 标志的有效期。

如果设备失联、标志无效、上一条 AC 读数过期，或时钟回拨导致时间顺序颠倒，下一条有效读数将重新建立基准。新的断开事件会清除上一次中断时长。时长使用单调时钟计算，避免将不相关的两个时间戳配对。

计数和最近的事件保存在各设备会话的内存中。MQTT 重连后保留历史记录。空闲会话被回收、凭据变更新建会话或进程重启后，计数从零开始。每次中断都计入总数，时间和时长只保留最近的值。如果在下次抓取前重启，尚未抓取的事件可能丢失。

### HTTP 端点

| 路径 | 用途 |
|---|---|
| `/probe` | 单台设备的读数和诊断信息。Basic 认证请求头缺失或无法解析时返回 401。参数错误、混用凭据或使用未启用的 URL 凭据时返回 400。会话池已满时请求新目标、服务正在停止或会话启动失败时返回 503。云端登录失败仍可能返回 200，请查看 `probe_success` |
| `/metrics` | 版本和会话池统计信息，包括 `ecoflow_exporter_build_info`、`ecoflow_exporter_sessions` 及创建、复用、回收、拒绝次数。无需设备账号和密码，不会触发登录 |
| `/healthz` | 服务存活检查，供 Docker 使用 |
| `/readyz` | 至少一台设备有有效的 SOC 和 AC 标志时返回 200，否则返回 503。多台设备应分别查看 `probe_success` |

### 采集诊断

`/probe` 每次只输出一个 `ecoflow_collection_state{state="…"} 1`。可用 `ecoflow_collection_state{state!="ready"} == 1` 找出尚未就绪的设备，再查看 `state`。

| `state` | 状态说明 |
|---|---|
| `starting`、`login`、`certification`、`connecting`、`subscribing` | 正在启动、登录 App、获取 MQTT 凭据、建立连接或等待订阅确认。首次抓取时可能短暂出现 |
| `login_failed`、`certification_failed` | App 登录或获取 MQTT 凭据失败。日志会区分 DNS、TLS、超时、HTTP 状态和 API 拒绝 |
| `connect_failed`、`connect_timeout`、`connect_rejected` | 连接失败、连接超时或 broker 明确拒绝连接。被拒绝时查看 `operation="connect"` 的返回码 |
| `subscription_failed`、`subscription_timeout`、`subscription_rejected` | 连接后尚未完成订阅就断线、等待订阅确认超时，或订阅被拒绝。检查地区、设备归属和 SN，不能仅凭订阅被拒就认定密码错误 |
| `waiting_data`、`no_data` | 本次订阅后尚未收到可解码的实时字段。超过 `ECOFLOW_STALE_SECONDS` 后从等待转为无数据，无法据此确认设备已离线 |
| `incomplete_data`、`stale_data` | 已收到数据，但电量或 AC 标志缺失、无效，或至少一项已过期。可通过 `ecoflow_metric_available` 和 `ecoflow_metric_age_seconds` 查看具体字段 |
| `disconnected`、`internal_error` | 订阅成功后连接中断，或采集线程遇到内部错误 |
| `ready` | 电量和 AC 标志同时可用，对应 `probe_success=1`。AC 标志为 0 时也可以就绪 |

**历史诊断**　以下指标按设备会话记录，重连后保留，会话回收或进程重启后重置。抓取只会读取快照，不会增加失败次数或刷新时间。

| `/probe` 指标 | 含义 |
|---|---|
| `ecoflow_last_success_timestamp_seconds` | 最近一次收到有效电量或 AC 更新，且两项都未过期时的本机接收时间。从未成功时省略。仅更新功率或累计电量、收到缓存或补读回复都不会刷新该时间 |
| `ecoflow_consecutive_failures` | 后台登录、获取凭据、连接或订阅失败以及连接中断的连续次数。核心数据恢复后归零。数据过期本身不增加计数 |
| `ecoflow_last_failure_timestamp_seconds{reason="…"}` | 最近一次后台失败的时间和原因。重试期间或恢复后仍可查看 |
| `ecoflow_mqtt_last_rejection_code{operation="…"}` | 最近一次被拒绝时的 MQTT 返回码。`connect` 表示连接，`property` 表示实时上报订阅，`get_reply` 表示补读回复订阅。只列出被拒绝的项目，没有可用返回码时省略 |
| `ecoflow_mqtt_reconnects_by_reason_total{reason="…"}` | 按上一次 MQTT 会话结束的原因统计实际重连尝试次数，合计等于原有的 `ecoflow_mqtt_reconnects_total`。首次连接不计入 |

例如，`state="subscription_rejected"` 且 `operation="get_reply"` 的返回码为 128，表示补读回复订阅被拒绝。如果当前已经是 `ready`，保留的拒绝码仅代表过去的事件。日志不会输出包含 SN 的 MQTT 主题。

**运行版本**　`/metrics` 中的 `ecoflow_exporter_build_info` 提供 `version`、`revision` 和 `python_version`。发布流程在构建时注入提交的完整 SHA。直接运行源码或使用未指定 `VCS_REF` 的本地镜像时，会显示 `revision="unknown"`。如果 Git 工作目录没有未提交的更改，可以执行 `docker build --build-arg VCS_REF="$(git rev-parse HEAD)" -t ecoflow-exporter:local .` 构建镜像。

### 数据更新与指标

`device` 标签来自 `device_name`，默认为 `river3`。每个字段独立计算距本地接收时间的间隔，接收时间与设备实际采样时间可能不同。失联、数据过期或从未收到数据时，对应的物理读数会被省略。有效的 0 仍会输出。**不能根据 AC 输入功率为 0 W 推断停电。**

| 指标 | 含义 |
|---|---|
| `ecoflow_battery_soc_percent`、`ecoflow_ac_connected` | 电量百分比、原生 AC 接入标志（1 表示已接入，0 表示未接入） |
| `ecoflow_ac_input_power_watts`、`ecoflow_ac_output_power_watts` | AC 输入、输出功率，输出取绝对值 |
| `ecoflow_ac_output_energy_wh` | 设备上报的 AC 输出累计电量，单位为瓦时（Wh） |
| `ecoflow_total_input_power_watts`、`ecoflow_total_output_power_watts`、`ecoflow_solar_input_power_watts` | 总输入、总输出和太阳能输入功率 |
| `ecoflow_metric_available`、`ecoflow_metric_age_seconds`、`ecoflow_metric_last_received_timestamp_seconds` | 通过 `metric` 标签区分各字段的可用性、距上次接收的时间间隔和上次接收时间 |
| `ecoflow_login_success`、`ecoflow_mqtt_connected`、`ecoflow_mqtt_subscribed` | 依次定位登录、MQTT 连接和订阅阶段的问题 |
| `ecoflow_telemetry_available`、`ecoflow_last_live_received_timestamp_seconds` | 是否至少有一项数据可用、最近一次收到可解码的非缓存数据的时间 |
| `ecoflow_read_requests_total` | 按 `reason="no_data"` 或 `reason="stale_data"` 统计补读尝试次数 |
| `ecoflow_cached_messages_total`、`ecoflow_decode_errors_total` | 缓存或回复消息数、解码错误数 |

订阅成功后，如果电量缺失或超出 0–100% 且没有其他有效电量来源，或者 AC 标志缺失或不为 0／1，就按 `no_data` 补读。如果电量、AC 标志或曾经收到的 AC 输入／输出功率超过有效期，则按 `stale_data` 补读。同一组中只要有有效且未过期的读数，就无需补读。默认情况下，收到数据后满 120 秒仍然有效，超过 120 秒才算过期。

补读只发送只读的 Protobuf GET 请求。每次尝试后默认至少等待 30 秒，数据正常时不会定期轮询。MQTT 保留消息、云端快照和 `get_reply` 不会刷新实时数据。断线后清除旧会话的读数并重连，授权失败时限制重试频率。

### AC 输出累计电量

Exporter 只读取[显示统计列表](vendor/ef_river3.proto)中明确带有数值的 `STATISTICS_OBJECT_AC_OUT_ENERGY`（类型 2）。[两台 R655 实测](VALIDATION.md)表明，每增加 1 约为 1 Wh。累计起点和重置条件尚未确认，因此使用 Gauge，读数回落时原样显示。这个值表示 AC 端向负载输出的累计电量，不能直接当作所选时段用电量、市电输入电量或 UPS 自身损耗。

使用即时查询将最新读数换算为度（kWh），另可单独检查可用性。

```promql
ecoflow_ac_output_energy_wh{job="ecoflow"} / 1000
```

```promql
ecoflow_metric_available{job="ecoflow",metric="ac_output_energy_wh"}
```

该字段独立计算新鲜度。缺失或过期不会触发补读，也不影响 `probe_success`。如果自定义告警匹配了所有 `ecoflow_metric_available` 序列，请限定需要监测的字段。

### 全局配置

| 环境变量 | 默认值 | 用途 |
|---|---|---|
| `ECOFLOW_API_HOST` | `api-cn.ecoflow.com` | 可通过目标的 `api_host` 覆盖 |
| `EXPORTER_IMAGE` | `ghcr.io/sqkkyzx/ecoflow-exporter:latest` | Compose 使用的镜像，测试开发版时请设为本地构建的镜像 |
| `EXPORTER_BIND_IP` | `127.0.0.1` | 宿主机映射端口的绑定地址，与 HTTP／HTTPS 无关 |
| `EXPORTER_ALLOW_LEGACY_QUERY` | `false` | 临时接受旧版 URL 凭据，不能与认证请求头混用 |
| `EXPORTER_TLS_ENABLED` | `false` | `true` 启用 HTTPS，`false` 使用纯 HTTP。也接受 `1` 和 `0` |
| `EXPORTER_TLS_CERT_FILE`、`EXPORTER_TLS_KEY_FILE` | `/run/exporter-tls/tls.crt`、`/run/exporter-tls/tls.key` | 启用 TLS 时使用，可同时指定其他路径 |
| `EXPORTER_TLS_SERVER_NAME` | `ecoflow-exporter` | 自签名证书默认使用的 SAN，也是 exporter 健康检查验证的名称 |
| `EXPORTER_PORT` | `9098` | Compose 默认映射到宿主机的同一端口 |
| `EXPORTER_LISTEN` | `0.0.0.0` | 直接运行时可调整，在 Compose 中固定监听容器内的所有网络接口 |
| `ECOFLOW_STALE_SECONDS` | `120` | 单个字段的过期时间，单位为秒 |
| `ECOFLOW_READ_COOLDOWN_SECONDS` | `30` | 两次补读尝试之间的最短间隔 |
| `ECOFLOW_RECONNECT_MIN_SECONDS`、`ECOFLOW_RECONNECT_MAX_SECONDS` | `5`、`300` | 重连退避的初始等待时间和上限，另有随机延迟 |
| `ECOFLOW_AUTH_RETRY_SECONDS` | `300` | 授权失败后的重试等待时间 |
| `ECOFLOW_SESSION_TTL_SECONDS` | `300` | 空闲会话的保留时间，应明显长于抓取间隔 |
| `ECOFLOW_MAX_SESSIONS` | `16` | 可同时保留的目标会话数上限 |
| `LOG_LEVEL` | `INFO` | 日志级别 |

API 主机、账号、密码和 SN 都相同时，抓取请求会复用同一条 MQTT 会话，更改显示名称不会建立新连接。不同设备或不同密码各占一个会话名额。创建新会话前，先回收空闲时间达到 TTL 的会话。如果会话池仍满，现有设备继续采集，新目标会收到 HTTP 503 和 `session pool full`，不会触发登录。更换密码时也需要可用名额。

如果已额外抓取 `/metrics`，可用 `increase(ecoflow_exporter_sessions_rejected_total[5m]) > 0` 检查会话池容量是否不足。该计数仅包含会话池满时被拒绝的请求。`ecoflow_exporter_sessions_evicted_total` 目前只统计空闲回收次数。停止服务时，所有会话共用 25 秒的等待期限，Compose 预留 30 秒。

## Mac 探测与验证范围

在 Mac 上双击 [start.command](probe/ecoflow-wifi-cloud-probe/start.command)。选 1 仅订阅，选 6 测试关闭 App 后的按需读取，选 5 查看最近一次本地结果。手动输入的密码会显示在终端中。手机号和 SN 保存在 `config/profile.json`（`0600`），密码由 macOS 钥匙串管理。探测结果保存在本机的 `.agents/probe/results/` 目录中。

v0.1.1 已在 Mac 上直接运行 Python，通过 `/probe` 获取中国区 RIVER 3 UPS 的实时电量和 AC 标志。150 秒内抓取 15 次，只登录一次。另一轮测试中，第 90 秒仍缺少 AC 标志，第 120 秒已就绪，随后观察到标志过期、补读和恢复。请为启动预留时间，并查看[验证记录](VALIDATION.md)了解测试范围。

- [验证记录](VALIDATION.md) · [测试方法](docs/TESTING.md) · [Mac 探测说明](probe/ecoflow-wifi-cloud-probe/README.md)
- [采集设计](docs/FINAL_SOLUTION.md) · [文件索引](docs/SOURCE_MAP.md) · [开发指南](AGENTS.md) · [待办清单](TODO.md)
- [Apache-2.0 许可证](LICENSE) · [协议来源与声明](NOTICE) · [第三方许可证](vendor/LICENSE)
