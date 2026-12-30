# 升级与迁移

[English](migration.md) · **简体中文** · [繁體中文](migration.zh-TW.md) · [返回首页](../README.zh-CN.md)

[快速开始](../README.zh-CN.md)将 Compose 文件和镜像固定到 **v0.8.0**。默认的 `latest` 随 `main` 成功构建而更新，可能与发布版不同。先确认正在运行的版本，再按来源版本选择步骤。

## 升级前

1. 在私有目录中备份原镜像标签或摘要、Compose 文件、`.env`、采集配置和自行调整的仪表盘或规则。保留现有 TLS 文件。
2. 对照[部署方式](deployment.zh-CN.md)和[抓取配置](configuration.zh-CN.md)，核对绑定地址、端口、协议和证书信任。Shell 中已导出的变量优先于 `.env`。
3. 重启会重置会话计数和最近的 AC 事件，期间发生的变化可能漏报。已入库的历史样本仍保存在监控系统中。

使用 `latest` 等浮动标签时，请在拉取前保留当前镜像，记录正在运行的镜像的实际仓库摘要。v0.1.1 的 Compose 文件将标签写死为 `latest`。回退时请将旧文件的 `image` 固定到已记录的摘要，例如 `ghcr.io/sqkkyzx/ecoflow-exporter@sha256:<digest>`。

## 从 v0.7.0 升级到 v0.8.0

可沿用现有 Basic Auth 任务和[示例告警](../examples/ALERTS.md)。原有 8 项设备指标的名称、单位和标签保持不变。[新增的 50 项可选读数](metrics.zh-CN.md#probe-可选读数)不会触发额外补读。`probe_success` 仍按电量和 AC 接入标志判断设备是否就绪。

- **存储和告警。** 计入各项读数的可用性、距接收的秒数和接收时间戳后，每台设备最多增加 200 条时间序列。使用 `ecoflow_metric_available` 自定义告警时，请通过 `metric` 指定要检查的读数。AC 输出电压和变流器温度可能在两次上报之间过期，缺值时请留空。
- **目标别名。** 为保持历史曲线连续，请保留现有标签。新版[抓取示例](configuration.zh-CN.md)保留非空的 `instance`，为空时用 `device_name` 补上。两者均有值时，exporter 的 `device` 标签取自 `device_name`。多台设备共用同一地址时，请确认每台设备在任务内都有唯一的 `instance`。
- **仪表盘。** 导入 [v0.8.0 Grafana 仪表盘](https://raw.githubusercontent.com/sqkkyzx/ecoflow-exporter/v0.8.0/examples/grafana.json)即可查看新增的电池与电芯面板。回退到 v0.7.0 后，这些面板将不再收到新读数。

## 从 v0.6.0 升级到 v0.7.0

新增睿 RIVER 3（`R651`）支持，抓取方式与 `R655` 相同。可沿用现有 Basic Auth 任务、标签和告警规则。添加新设备时，在[抓取配置](configuration.zh-CN.md)中填写完整 SN 和唯一别名。

查看 `ecoflow_device_info` 中的 `model="RIVER 3"`。功率可能先于原生 AC 接入标志出现。等到 `probe_success=1` 再确认电量和 AC 状态均有效且未过期。回退至 v0.6.0 后，`R651` 将停止实时采集和按需补读。

## 从 v0.5.0 升级到 v0.6.0

沿用现有 Basic Auth 任务、SN、别名和告警规则。同一 exporter 进程内，API 主机、账号和密码均相同的设备改为共用一次云端登录和一条 MQTT 连接。`ECOFLOW_MAX_SESSIONS` 仍按设备计数。更换密码时，请为新旧设备会话并存预留名额，直至旧会话空闲回收。

**逐台检查** `probe_success`。单台设备订阅被拒或超时时，其他设备仍可就绪。共享连接断开时，使用该连接的所有设备都会清空实时读数。重连后 AC 事件计数保留，下一次有效标志重新建立配对基准。

在 `/metrics` 中对比 `ecoflow_exporter_sessions`（设备会话数）、`ecoflow_exporter_account_sessions`（账号会话数，含重试等待）和 `ecoflow_exporter_mqtt_connections`（已连接的账号会话数）。请勿跨设备汇总 `/probe` 中的登录、获取凭据和连接尝试次数，同一次操作可能在多台设备上计数。

新增的 `ECOFLOW_MQTT_CREDENTIAL_TTL_SECONDS` 默认为 `86400`。旧版 Compose 文件沿用 exporter 默认值。如需调整，请参照 [compose.yaml](../compose.yaml) 将此变量传入容器。详见[重连和 MQTT 凭据](configuration.zh-CN.md#重连和-mqtt-凭据)。

## 从 v0.4.0 升级到 v0.5.0

**从任一版本升级前，都请逐台核对 [SN 前缀](devices.zh-CN.md)。** v0.5.0 仅为 `R655` 和 `R654` 启用实时采集和按需补读，其中 `R654` 仍属试验性支持。受支持的设备可沿用 v0.4.0 的 Basic Auth 任务、标签和规则。

如果前缀不受支持，或设备上报的产品 ID 与前缀冲突，升级前能看到的读数可能消失。MQTT 订阅成功后，`ecoflow_collection_state` 显示 `unsupported_model` 或 `model_conflict`。Exporter 不输出物理读数，也不发送 GET 请求。此时可能同时出现 `up=1` 和 `probe_success=0`。这种状态持续两分钟后，[示例规则](../examples/ALERTS.md)可能触发 `EcoFlowTelemetryUnavailable` 告警。

新增的 `ecoflow_device_info` 单独提供型号及其识别依据，原有序列的标签不变。如需查看型号表，请在升级后手动导入新版 [Grafana 仪表盘](../examples/GRAFANA.md)。搭配 v0.4.0 使用时，型号表会留空。

## v0.2.0 和 v0.3.0 用户还需检查告警

可沿用现有 Basic Auth 任务，并按上文核对 v0.5.0 的设备兼容性。v0.3.0 在 `/probe` 新增 `ecoflow_collection_state`，在 `/metrics` 新增 `ecoflow_exporter_build_info`。v0.4.0 增加可选的 AC 输出累计电量 `ecoflow_ac_output_energy_wh`。即使核心数据仍有效，该读数也可能回退或缺失。如果自定义告警匹配所有 `ecoflow_metric_available` 序列，请限定需要监测的字段。

## 从 v0.1.1 迁移到 Basic Auth

v0.1.1 使用 URL 传递凭据。自 v0.2.0 起，`/probe` 默认要求 Basic Auth。建议同时切换 exporter 和采集端。

1. 每个账号单独配置任务。从目标标签移除 `account`、`password`，改用任务的 `basic_auth` 中的 `username` 和 `password`，也可使用凭据文件。删除 `__param_account` 和 `__param_password` 规则。设置 `follow_redirects: false`。
2. 保留将 `sn` 复制到 `__param_sn` 的规则。从 `labeldrop` 移除 `sn`，删除以 SN 覆盖 `instance` 的规则。将 `instance` 设为唯一别名并复制到 `__param_device_name`。此前按 `instance` 匹配序列号的面板和规则改查 `sn`。
3. 更新 [Compose 文件](../compose.yaml)。默认端口绑定到回环地址。跨主机部署需显式选择采集端可达的地址，并保护传输链路。HTTP 会明文传输 Basic Auth 凭据。

**分步迁移。** 如果必须先升级 exporter，可在新版部署中临时设置 `EXPORTER_ALLOW_LEGACY_QUERY=true`。旧版 Compose 文件不会转发该开关。单次请求不能混用 URL 凭据和认证请求头。这个开关独立于 TLS。重新加载采集配置，确认目标 URL 仅保留 SN 等参数，已无账号和密码，然后设置 `EXPORTER_ALLOW_LEGACY_QUERY=false` 并重建 exporter。历史标签和访问日志不会自动清除。

## 应用并验证 v0.8.0

在部署目录的 `.env` 中更新 `EXPORTER_IMAGE` 一行，保留其他设置。在 Compose 目录执行命令。

```dotenv
EXPORTER_IMAGE=ghcr.io/sqkkyzx/ecoflow-exporter:v0.8.0
```

下列每条命令都要沿用原来的项目名和 Compose 文件组合。原部署使用 [HTTPS 覆盖文件](../compose.https.yaml)时，请将下方所有 `docker compose` 换成 `docker compose -f compose.yaml -f compose.https.yaml`。如果未指定 `EXPORTER_TLS_ENABLED`，漏掉覆盖文件会使服务切回 HTTP。

```sh
docker compose config --quiet
docker compose pull ecoflow-exporter
docker compose up -d --wait ecoflow-exporter
docker compose ps
```

如有改动，重新加载采集配置。在 `/metrics` 检查 `ecoflow_exporter_build_info` 中的 `version="0.8.0"`，再按各设备实际的 `job` 和 `instance` 逐台查询。受支持设备的电池电量和 AC 状态均有效且未过期时，以下两项应都返回 `1`。

```promql
up{job="ecoflow",instance="home-ups"}
```

```promql
probe_success{job="ecoflow",instance="home-ups"}
```

另查 `model`、`series` 和 `identification`。Exporter 在登录前就可以通过 SN 推测型号，仅凭这条指标无法确认已采集到实时数据。

```promql
ecoflow_device_info{job="ecoflow",instance="home-ups"}
```

未通过时参阅[故障排查](troubleshooting.zh-CN.md)。如需回退，同时恢复原镜像引用、配套的 Compose 文件和采集配置，重建服务并重新加载采集端。退回 v0.1.1 会重新引入 URL 暴露凭据的风险。
