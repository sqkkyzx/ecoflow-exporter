# 故障排查

[English](troubleshooting.md) · **简体中文** · [繁體中文](troubleshooting.zh-TW.md) · [返回首页](../README.zh-CN.md)

先选定一个目标，将 `ecoflow` 和 `home-ups` 换成实际的任务名和实例别名。按顺序在 Prometheus 或 VictoriaMetrics 中执行查询。

分享诊断信息时，只提供版本、时间、状态和脱敏的错误码。请移除凭据、令牌、完整 SN、抓取 URL 和原始消息。目标设置请参阅[配置说明](configuration.zh-CN.md)。

## 1. 采集端能否抓取目标？

```promql
up{job="ecoflow",instance="home-ups"}
```

- **1** 表示抓取成功。继续第 2 步。
- **0** 表示抓取失败。查看目标的最近一次错误，对照下表检查 HTTP 状态。
- **查不到序列**表示没有匹配的目标。核对数据源、任务名、实例别名和采集端生效的配置。确认设备任务抓取 `/probe`，并保留目标标签 `sn`。可用以下查询检查是否已连续五分钟没有抓取状态。

```promql
absent_over_time(up{job="ecoflow",instance="home-ups"}[5m])
```

**没有 HTTP 响应时**，请从采集端所在网络检查 exporter 地址、端口、协议和 `/healthz`。主机绑定 `127.0.0.1` 时只接受本机连接。使用 HTTPS 时，检查证书有效期、受信任的 CA 及证书 SAN 中的名称。请保持证书验证开启。参阅[部署说明](deployment.zh-CN.md)。

| HTTP 结果 | 排查方法 |
|---|---|
| `/probe` 返回 200 | 请求已被接受。即使 HTTP 状态为 200，也要查看 `probe_success`。 |
| 400 | 检查 SN、地区、账号格式和别名。`sn` 只能传一次，其他可选参数为 `device_name` 和 `api_host`。移除重复参数、未知参数和 URL 中的凭据。参阅[迁移说明](migration.zh-CN.md)。 |
| 401 | 只发送一个有效的 Basic 认证请求头。用户名填写账号，密码填写 App 密码。确认代理转发 `Authorization`。请求头缺失、重复或格式错误时，exporter 在云端登录前就会拒绝请求。 |
| 404 | 检查路径和反向代理的重写规则。设备路径为 `/probe`，末尾不带斜杠。 |
| 414 | 请求 URI 过长。请检查重标记规则，移除多余参数。 |
| `/probe` 返回 503 | `session pool full` 请按下文检查容量。`exporter stopping` 请等待 `/healthz` 恢复。`probe unavailable` 请在 exporter 日志中检查会话启动或探测错误。 |
| `/healthz` 返回 503 | 服务正在停止。检查容器状态和启动日志。 |
| `/readyz` 返回 503 | 尚无就绪会话。确认已开始抓取设备，再按下文逐台排查。此端点只需一台设备就绪便会返回 200。 |

**仅新目标抓取失败时**，请在 `/metrics` 查看 `ecoflow_exporter_sessions` 和 `ecoflow_exporter_sessions_rejected_total`。将会话数与 `ECOFLOW_MAX_SESSIONS`（默认 16）比较。密码变更后，在旧会话过期前需要额外名额。请等待空闲会话回收，或按目标数量调整容量。`ECOFLOW_SESSION_TTL_SECONDS`（默认 300）应明显大于抓取间隔，避免重复登录和事件历史丢失。

## 2. 核心读数是否就绪？

```promql
probe_success{job="ecoflow",instance="home-ups"}
```

**1** 表示电量和 AC 标志都有效且未过期。若缺少可选读数，转至第 4 步。**0** 表示尚未满足所有就绪条件。刚启动时可以等待几轮抓取，再检查状态。若 `up=1` 却查不到该序列，确认选中的是设备任务，并检查是否有指标过滤规则移除了 `probe_success`。

## 3. 采集停在哪个阶段？

```promql
ecoflow_collection_state{job="ecoflow",instance="home-ups"} == 1
```

查看当前的 `state` 标签。若要找出全部未就绪设备，使用 `ecoflow_collection_state{job="ecoflow",state!="ready"} == 1`。

| 状态 | 含义和处理建议 |
|---|---|
| `starting`、`login`、`certification` | 依次表示正在启动会话、登录或获取 MQTT 凭据。若持续停留，请按[指标参考](metrics.zh-CN.md)检查登录和获取凭据的尝试次数。 |
| `connecting`、`subscribing` | 正在连接 MQTT 或等待订阅确认。若反复出现，请检查对外网络连接。 |
| `login_failed` | 检查地区、账号和 App 密码。查看日志中的 DNS、TLS、超时、HTTP 状态或 API 拒绝信息。认证失败后默认延迟重试。 |
| `certification_failed` | 已登录，但未取得 MQTT 凭据。检查 API 连通性和账号权限。 |
| `connect_failed`、`connect_timeout` | MQTT 连接失败或超时。请检查 DNS、到 MQTT 服务器的出站 TLS 连接、本机时间和受信任的根证书。 |
| `connect_rejected` | MQTT 服务器拒绝连接。查看 `operation="connect"` 的返回码。 |
| `subscription_failed`、`subscription_timeout` | 未能发出订阅请求、完成订阅前断线，或未及时收到订阅确认。请检查同账号其他设备是否仍就绪。 |
| `subscription_rejected` | 先确认哪一项订阅被拒绝，再核对地区、SN 及账号对设备的访问权限。不能仅凭订阅被拒就认定密码错误。 |
| `unsupported_model` | 已订阅，但配置的 SN 前缀不支持采集读数。请核对[设备型号表](devices.zh-CN.md)。仅凭产品 ID 无法启用采集。 |
| `model_conflict` | 已知的型号信息相互矛盾。请核对设备 SN 并纠正目标配置错误。MQTT 重连不会清除冲突，该状态保留到设备会话回收。 |
| `waiting_data`、`no_data` | 尚未收到可解码的实时字段。超过 `ECOFLOW_STALE_SECONDS` 后转为 `no_data`。请检查设备 Wi-Fi，并对比实时消息和缓存回复。两种状态都无法证明设备已离线。 |
| `incomplete_data`、`stale_data` | 核心字段缺失、无效或已有读数过期。按第 4 步找出具体字段。 |
| `disconnected` | 订阅成功后 MQTT 断线。查看重连尝试次数并等待新的实时上报。 |
| `internal_error` | 记录版本和脱敏的错误类型，检查下次尝试能否恢复。 |
| `ready` | 两个核心字段均可用。AC 标志为 0 也是有效读数。 |

被拒绝时，可用以下查询检查具体操作和返回码。

```promql
ecoflow_mqtt_last_rejection_code{job="ecoflow",instance="home-ups"}
```

`property` 表示实时上报订阅。`get_reply` 的返回码为 128 表示补读回复订阅被拒绝。故障恢复后仍可能保留拒绝码或 `ecoflow_last_failure_timestamp_seconds`。请结合当前状态和 `ecoflow_last_success_timestamp_seconds` 判断故障是否仍在持续。

### 只有一台设备异常，还是整个账号异常？

- **单台设备异常。** 若共用连接的其他设备仍就绪，请核对异常设备的 SN 和访问权限。订阅被拒后，该设备等待 `ECOFLOW_AUTH_RETRY_SECONDS`（默认 300 秒）再订阅。订阅超时或请求未能进入本地队列时，该设备单独退避重试。设备停止上报时，补读冷却时间也单独计算。
- **所有设备异常。** 若服务器明确拒绝该连接上所有在用设备的订阅，exporter 会按认证冷却时间刷新 MQTT 凭据并重连。若 `connect_rejected` 的返回码为 134 或 135，会优先用现有登录令牌获取新凭据。详见[凭据和重试设置](configuration.zh-CN.md#重连和-mqtt-凭据)。共享连接断开会清除该连接上所有设备的实时读数，重连后需等待新上报。

### 因型号问题无法采集时

自 **v0.5.0** 起，`unsupported_model` 和 `model_conflict` 均会导致 `probe_success=0`。Exporter 会省略物理读数并停止发送 GET。请查看 `ecoflow_device_info` 的 `identification` 标签，确认识别依据。

```promql
ecoflow_device_info{job="ecoflow",instance="home-ups"}
```

若型号查询没有结果，请在 `/metrics` 查看 `ecoflow_exporter_build_info`。**v0.4.0** 不提供型号指标和这两种状态。若使用 **v0.5.0** 或更新版本，请确认采集端保留了此指标，且选中了正确的设备抓取任务。

## 4. 缺少哪个字段？

```promql
ecoflow_metric_available{job="ecoflow",instance="home-ups"} == 0
```

```promql
ecoflow_metric_age_seconds{job="ecoflow",instance="home-ups"}
```

| 现象 | 下一步检查 |
|---|---|
| 某个字段没有接收时间 | 目前会话中缺少带有有效时间戳的读数。检查 `ecoflow_live_messages_total`、`ecoflow_cached_messages_total` 和 `ecoflow_decode_errors_total`。仅有补读回复无法刷新读数。 |
| 距上次接收已超过有效期 | 检查哪个字段停止更新，以及 `ecoflow_read_requests_total` 和 `ecoflow_read_errors_total` 是否增加。请考虑冷却期。请求成功入队无法确认实时数据已返回。 |
| 怀疑 AC 断开 | 检查 `ecoflow_ac_connected` 和 `metric="ac_connected"` 的可用性。输入功率为零、电压为零或 MQTT 断线均无法证明停电。 |
| 短暂中断没有时长 | 查看 [AC 事件计数](metrics.zh-CN.md)。缺少状态变化或有效上报不连续时，可能无法配对。时长未知时请留空。 |
| 累计电量为空或触发自定义告警 | 检查 `metric="ac_output_energy_wh"`。累计电量为可选字段。请将核心读数告警限定在 `battery_soc_percent` 和 `ac_connected`。 |
| 查询有结果，但 Grafana 面板为空 | 检查选中的任务和实例、别名是否唯一、是否保留 `sn` 标签，以及是否有多个采集副本产生重复序列。参阅[仪表盘说明](../examples/GRAFANA.md)。 |
