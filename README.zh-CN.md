# EcoFlow RIVER 3 UPS Exporter

[English](README.md) · **简体中文** · [繁體中文](README.zh-TW.md)

[![Release](https://img.shields.io/github/v/release/sqkkyzx/ecoflow-exporter)](https://github.com/sqkkyzx/ecoflow-exporter/releases)
[![Build](https://github.com/sqkkyzx/ecoflow-exporter/actions/workflows/publish-container.yml/badge.svg?branch=main)](https://github.com/sqkkyzx/ecoflow-exporter/actions/workflows/publish-container.yml)
[![GHCR](https://img.shields.io/badge/ghcr.io-amd64%20%7C%20arm64-2496ed)](https://github.com/sqkkyzx/ecoflow-exporter/pkgs/container/ecoflow-exporter)
[![Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE)

用 Prometheus 或 vmagent 监测 EcoFlow 的**电池电量、AC 接入状态、功率和累计输出电量**。Exporter 独立于手机 App 连接 EcoFlow 云端。只要连续收到有效的断开和恢复信号，就能记录两次抓取之间的短暂中断及其时长。

[快速开始](#快速开始) · [支持的设备](docs/devices.zh-CN.md) · [指标参考](docs/metrics.zh-CN.md) · [故障排查](docs/troubleshooting.zh-CN.md)

[![Grafana 模拟数据示例，AC 中断 18 分钟，采集保持正常](docs/assets/grafana-overview.png)](docs/assets/grafana.png)

*Grafana 模拟数据示例。AC 断开了 18 分钟，期间 MQTT 和 HTTP 抓取都正常。[查看 v0.5.0 仪表盘](docs/assets/grafana.png)*

## 我的设备能用吗？

| 设备 | v0.8.0 支持情况 |
|---|---|
| 中国区睿 RIVER 3 UPS（`R655`）和睿 RIVER 3（`R651`） | [实机测试](docs/development/validation.md)已读到电池电量、原生 AC 接入标志、功率和 AC 输出累计电量 |
| RIVER 3（`R654`） | 可试用，尚未实机验证 |
| RIVER 3 Plus（`R631`）、DELTA 2（`R331`）、RIVER 2 Pro（`R62`） | 仅识别型号，不提供实时读数或按需补读 |
| 其他 SN 前缀 | 不提供实时读数，详见[兼容性说明](docs/devices.zh-CN.md) |

**v0.8.0** 在 v0.7.0 原有 8 项读数的基础上[新增 50 项可选读数](docs/metrics.zh-CN.md)，包括电池循环次数（`ecoflow_battery_cycles`）、电流和电芯压差。6 分钟实测中，两台 R655 各上报了 55 种读数，一台 R651 上报了 58 种。单次抓取的读数可能更少。

**从 v0.4.0 升级前**，请先按[迁移指南](docs/migration.zh-CN.md)核对 SN 前缀。其他地区和固件尚未验证。

这是非官方的只读工具。设备需要通过 Wi-Fi 连接 EcoFlow 云端，采集依赖 App 的私有接口。无需申请开发者密钥。部署前请确认能在 App 中看到设备在线，部署后再验证退出 App 时设备能否持续上报。

## 快速开始

用 Docker Compose v2 启动 exporter，假设 Prometheus 或 vmagent 已直接运行在 Docker 宿主机上。使用 vmagent 时需已有可查询的远程存储。**HTTP 会明文传输 Basic Auth 凭据**，这里仅发布到本机回环地址。采集端在容器或另一台主机上时，请先看[容器网络与 HTTPS 部署](docs/deployment.zh-CN.md)。

### 1. 启动 exporter

在新建的空目录中执行以下命令，下载 v0.8.0 的 Compose 文件并固定镜像版本。Exporter 的 `.env` 无需填写设备账号、密码或序列号。测试源码时可[在本地构建](CONTRIBUTING.md#test-a-local-build)。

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

返回 `ok` 表示进程已启动。首次抓取 `/probe` 时，exporter 才会登录云端。同一进程内，API 主机、账号和密码均相同的设备共用一次登录和一条 MQTT 连接。订阅、读数和 AC 事件历史按设备分别维护。

### 2. 添加一台设备

将以下示例合并到采集端的私有配置文件，三个占位符分别填入**中国区手机号、App 密码和完整设备 SN**。短信验证码无法代替密码。已有 `scrape_configs` 时只追加下面的 job，保留原有配置。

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

保存并重新加载采集配置。每台设备使用唯一的 `instance` 别名。SN 会出现在抓取地址、目标页面和指标标签中，需限制访问。请勿提交填有真实信息的配置。[凭据文件、多设备和多账号示例](docs/configuration.zh-CN.md)

### 3. 确认已读到设备数据

首次登录、订阅和等待设备上报可能需要几分钟。在 Prometheus 或 VictoriaMetrics 中依次查询。

| 查询 | 预期结果 |
|---|---|
| `up{job="ecoflow",instance="home-ups"}` | `1` 表示抓取成功 |
| `ecoflow_device_info{job="ecoflow",instance="home-ups"}` | 查看型号和识别依据，登录前也可能出现 |
| `probe_success{job="ecoflow",instance="home-ups"}` | `1` 表示电池电量和 AC 状态都已收到且未过期 |
| `ecoflow_battery_soc_percent{job="ecoflow",instance="home-ups"}` | 电池剩余百分比，`0` 也是有效值 |
| `ecoflow_ac_connected{job="ecoflow",instance="home-ups"}` | `1` 表示 AC 已接入，`0` 表示未接入，缺值表示未知 |

**抓取成功却没有电量？** 查询 `ecoflow_collection_state{job="ecoflow",instance="home-ups"}`，按 `state` [排查登录、订阅或数据过期问题](docs/troubleshooting.zh-CN.md)。

`/probe` 提供单台设备的数据。`/metrics` 提供版本和会话池统计。`/healthz` 检查进程是否存活，`/readyz` 在至少一台设备就绪时返回 200。多台设备请分别检查 `probe_success`。

## 如何看功率和电量？

- **功率（W）** 用 `ecoflow_ac_input_power_watts` 和 `ecoflow_ac_output_power_watts` 查看当前输入和输出。
- **电量（kWh，度）** 用即时查询 `ecoflow_ac_output_energy_wh{job="ecoflow",instance="home-ups"} / 1000` 查看设备最近上报的 AC 输出累计电量。累计起点和重置条件尚未确认，读数可能回落。不能直接用它计算今日用电、市电费用或 UPS 损耗。

AC 状态取自设备的接入标志。仅凭 `0 W`、数据缺失或 MQTT 断线无法判断停电。云端没有送达的变化也无法还原。启用告警前，请核对实机标志和市电状态的对应关系。

## 仪表盘和告警

- 在 Grafana 导入 [v0.8.0 仪表盘 JSON](https://raw.githubusercontent.com/sqkkyzx/ecoflow-exporter/v0.8.0/examples/grafana.json)，选择存有上述指标的 Prometheus 兼容数据源，再选择 `ecoflow` 和 `home-ups`。[导入说明](examples/GRAFANA.md)
- [8 条告警规则](examples/ALERTS.md)覆盖 AC 中断、低电量和采集异常。请按实际设备别名调整[规则文件](examples/vmalert.yml)，再配置通知渠道。

两项均可选。Exporter 不会自动安装仪表盘、加载规则或发送通知。

## 更多文档

| 我想了解 | 入口 |
|---|---|
| 部署和维护 | [网络与 HTTPS](docs/deployment.zh-CN.md) · [抓取和环境变量](docs/configuration.zh-CN.md) · [升级迁移](docs/migration.zh-CN.md) |
| 设备和数据 | [兼容性与型号识别](docs/devices.zh-CN.md) · [指标与查询](docs/metrics.zh-CN.md) · [故障排查](docs/troubleshooting.zh-CN.md) |
| 本机验证 | [可选的 Mac 探测工具](probe/ecoflow-wifi-cloud-probe/README.md) |

[更新记录](CHANGELOG.md) · [参与开发](CONTRIBUTING.md) · [许可证](LICENSE) · [第三方声明](NOTICE) · [协议许可证](vendor/LICENSE)
