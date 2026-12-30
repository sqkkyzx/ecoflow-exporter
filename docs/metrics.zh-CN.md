# 指标参考

[English](metrics.md) · **简体中文** · [繁體中文](metrics.zh-TW.md) · [返回首页](../README.zh-CN.md)

本文适用于 **v0.8.0**。用 `up` 检查抓取是否成功，用 `probe_success` 检查设备是否就绪，再用 `ecoflow_metric_available` 检查单个读数。检查失败时请参阅[故障排查](troubleshooting.zh-CN.md)。

## 端点和标签

| GET 路径 | 返回 200 的含义 |
|---|---|
| `/probe` | Exporter 已接受单台设备的请求。云端登录或数据采集可能仍在进行或已经失败。请在设备抓取任务中使用 Basic 认证。 |
| `/metrics` | 可以获取版本和会话池统计。请另建不带设备凭据的抓取任务，此端点不会触发登录。 |
| `/healthz` | 服务正在运行。Docker 使用此端点检查存活状态。 |
| `/readyz` | 至少一个设备会话已就绪。其他设备仍可能缺少读数。 |
| `/` | 列出可用路径。 |

`/probe` 的每个样本都带有 `device` 标签，值取自 `device_name`，默认为 `river3`。[采集端](configuration.zh-CN.md) 添加 `job`、`instance` 和 `sn` 标签并生成 `up`。原始响应不含 SN。请为每个目标设置不同的别名。下文查询假定 `job="ecoflow"`。

以 `_total` 结尾的指标为计数器（Counter），其余 exporter 指标为仪表值（Gauge）。时间戳以 exporter 主机的 Unix 秒为单位，反映本地观测时间，可能与设备采样时间不同。

## `/probe` 设备型号识别

每次 `/probe` 响应都包含一条 `ecoflow_device_info`，值固定为 1，登录前也会显示。`model` 和 `series` 标签表示推测的型号和系列。`identification` 表示识别依据，取值为 `sn_prefix`、`product_id`、`sn_and_product_id`、`unknown` 或 `conflict`。

```promql
ecoflow_device_info{job="ecoflow"}
```

若能看到型号却没有读数，请检查[设备支持范围](devices.zh-CN.md)。订阅后处于 `unsupported_model` 或 `model_conflict` 状态时，不输出物理读数，不发送按需 GET，且 `probe_success=0`。**v0.4.0** 没有这个指标和这两种状态，参阅[升级说明](migration.zh-CN.md)。

## `/probe` 设备读数

| 指标 | 单位和含义 |
|---|---|
| `ecoflow_battery_soc_percent` | 电池荷电状态（SOC），范围 0–100%。 |
| `ecoflow_ac_connected` | 原生 AC 充电器接入标志。1 表示已接入，0 表示未接入。请用实机核对该标志与市电状态的对应关系。 |
| `ecoflow_ac_input_power_watts` | AC 瞬时输入功率，单位 W。 |
| `ecoflow_ac_output_power_watts` | AC 输出功率绝对值，单位 W。 |
| `ecoflow_ac_output_energy_wh` | 设备上报的 AC 端向负载输出的累计电量，单位 Wh。 |
| `ecoflow_total_input_power_watts` | 总输入功率，单位 W。 |
| `ecoflow_total_output_power_watts` | 总输出功率绝对值，单位 W。 |
| `ecoflow_solar_input_power_watts` | 太阳能输入功率，单位 W。 |

### 常用检查

| 查询 | 含义 |
|---|---|
| `ecoflow_battery_soc_percent{job="ecoflow",sn="YOUR_DEVICE_SN"}` | 按 SN 查看单台设备的电量。请在本地替换占位符。 |
| `ecoflow_battery_soc_percent{job="ecoflow"} < 30` | 电量偏低。[示例规则](../examples/ALERTS.md)还会检查是否低于 10%。 |
| `ecoflow_ac_connected{job="ecoflow"} == 0` | 设备报告 AC 未接入。 |
| `ecoflow_metric_available{job="ecoflow",metric="ac_connected"} == 0` | AC 标志未知或过期。请单独设置数据缺失告警。 |

### 数据有效期

每个字段从上次收到实时上报起单独计时。默认 `ECOFLOW_STALE_SECONDS=120`，满 120 秒仍有效，超过后省略对应读数。断线会清除实时读数。明确上报的零值会保留，缺值时不补零。MQTT 保留消息、`get_reply`、云端快照和重复抓取均不会刷新字段。

`metric` 标签的值为去掉 `ecoflow_` 前缀的字段名，例如 `ac_connected`。

| 指标 | 含义 |
|---|---|
| `ecoflow_metric_available{metric="…"}` | 订阅有效、读数有效且未过期时为 1，否则为 0。 |
| `ecoflow_metric_age_seconds{metric="…"}` | 距上次接收的秒数。读数过期后仍可能显示。 |
| `ecoflow_metric_last_received_timestamp_seconds{metric="…"}` | 所选有效读数的接收时间。缺少有效读数时，两项时间指标均省略。 |
| `ecoflow_telemetry_available` | 至少有一项读数可用时为 1，只有功率数据也满足条件。 |

### AC 输出累计电量

[两台 R655 的实测](development/validation.md)显示，每增加 1 约为 1 Wh。Exporter 原样显示设备读数，包括数值回落。累计起点和重置条件未知。请勿对该 Gauge 使用 `increase()`，也不能直接用它计算所选时段的用电量、市电费用或 UPS 自身损耗。此项缺失或过期不会触发补读，也不影响 `probe_success`。

用即时查询将最新读数换算为度（kWh），可另行检查可用性。

```promql
ecoflow_ac_output_energy_wh{job="ecoflow"} / 1000
```

```promql
ecoflow_metric_available{job="ecoflow",metric="ac_output_energy_wh"}
```

### AC 事件

| 指标 | 含义 |
|---|---|
| `ecoflow_ac_outages_total` | 观测到 AC 标志从 1 变为 0 的次数。 |
| `ecoflow_ac_restores_total` | 观测到标志从 0 变为 1 的次数。 |
| `ecoflow_ac_last_outage_timestamp_seconds` | 最近一次收到断开事件的时间。 |
| `ecoflow_ac_last_restore_timestamp_seconds` | 最近一次收到恢复事件的时间。 |
| `ecoflow_ac_last_outage_duration_seconds` | 最近一对连续观测到的断开和恢复之间的秒数，以单调时钟计时。新的断开会清除上一次时长。 |

第一个有效标志只建立基准。启动时标志为 0，之后变为 1，会计入一次恢复，但中断时长未知。重复上报相同有效标志可以维持连续性。断线、标志无效或过期、时钟回拨都会打断连续性。缺少时长时，请勿直接将最近两个事件的时间戳相减。

两次抓取之间如连续观测到 `1 → 0 → 1`，两个计数器各增加 1。云端未送达的变化无法计入。样本充足时，可用以下查询检查近期中断。

```promql
increase(ecoflow_ac_outages_total{job="ecoflow"}[2m]) > 0
```

## `/probe` 可选读数

v0.8.0 在原有 8 项设备读数的基础上新增 **50 项可选 Gauge**，每台设备最多可提供 58 项读数。[字段映射表](../ecoflow_exporter/measurements.py)只从下列各项对应的实时 Protobuf 帧中取值。其他命令和 JSON 中的同名字段不会更新这些读数。不同设备可能只上报其中一部分。

各项读数的可用性、接收时间和数据年龄独立计算。字段缺失或无效时，保留上次有效值及其原接收时间。该值过期后，省略读数并将可用性设为 0。明确上报的零值仍然有效。告警应只检查所需字段。例如，可用以下查询逐台检查电池温度是否可用。

```promql
ecoflow_metric_available{job="ecoflow",metric="battery_temperature_celsius"}
```

这些读数可使 `ecoflow_telemetry_available` 变为 1。它们不会触发额外补读，不参与 `probe_success` 判断，也不会单独刷新 `ecoflow_last_success_timestamp_seconds`。AC 接入状态仍然只看原生 AC 接入标志。

### BMS 心跳帧 `32/50`（26 项）

Exporter 将 mV、mA、mAh 分别除以 1,000，换算为 V、A、Ah。Ah 表示电荷量，AC 输出累计电量另以 Wh 表示。健康度估计值、循环次数和累计充放电容量均由 BMS 上报，计算方式和重置条件尚未验证。故障、告警和保护状态按原始数值输出，不推断代码含义。

| 指标 | Protobuf 字段 | 单位和含义 |
|---|---|---|
| `ecoflow_battery_voltage_volts` | `vol` | 电池包电压（V） |
| `ecoflow_battery_current_amperes` | `amp` | 电池包电流（A），保留上报的正负号 |
| `ecoflow_battery_temperature_celsius` | `temp` | 电池温度（°C） |
| `ecoflow_battery_cycles` | `cycles` | 上报的循环次数 |
| `ecoflow_battery_soh_percent` | `soh` | 电池健康度（SOH，%） |
| `ecoflow_battery_real_soh_percent` | `real_soh` | BMS 上报的 real SOH 估计值（%） |
| `ecoflow_battery_cycle_soh_percent` | `cycle_soh` | BMS 上报的循环健康度估计值（%） |
| `ecoflow_battery_design_capacity_ah` | `design_cap` | 设计容量（Ah） |
| `ecoflow_battery_full_capacity_ah` | `full_cap` | 满充容量（Ah） |
| `ecoflow_battery_remaining_capacity_ah` | `remain_cap` | 剩余容量（Ah） |
| `ecoflow_battery_charged_ah` | `accu_chg_cap` | 累计充入容量（Ah） |
| `ecoflow_battery_discharged_ah` | `accu_dsg_cap` | 累计放出容量（Ah） |
| `ecoflow_battery_input_power_watts` | `input_watts` | 电池输入功率（W） |
| `ecoflow_battery_output_power_watts` | `output_watts` | 电池输出功率（W） |
| `ecoflow_battery_cells_in_series` | `cell_series_num` | 串联电芯数量 |
| `ecoflow_battery_cell_min_voltage_volts` | `min_cell_vol` | 最低电芯电压（V） |
| `ecoflow_battery_cell_max_voltage_volts` | `max_cell_vol` | 最高电芯电压（V） |
| `ecoflow_battery_cell_voltage_difference_volts` | `max_vol_diff` | 上报的电芯压差（V） |
| `ecoflow_battery_cell_min_temperature_celsius` | `min_cell_temp` | 最低电芯温度（°C） |
| `ecoflow_battery_cell_max_temperature_celsius` | `max_cell_temp` | 最高电芯温度（°C） |
| `ecoflow_battery_balance_state` | `balance_state` | 电芯均衡状态码 |
| `ecoflow_battery_fault_code` | `bms_fault` | BMS 故障码 |
| `ecoflow_battery_alarm_state_1` | `bms_alarm_state1` | BMS 告警状态 1 |
| `ecoflow_battery_alarm_state_2` | `bms_alarm_state2` | BMS 告警状态 2 |
| `ecoflow_battery_protection_state_1` | `bms_protect_state1` | BMS 保护状态 1 |
| `ecoflow_battery_protection_state_2` | `bms_protect_state2` | BMS 保护状态 2 |

### 显示帧 `254/21`（21 项）

设置项仅供读取。开关值 1 表示启用，0 表示关闭。UPS 告警标志和各模块的错误码保留设备上报的原值。

| 指标 | Protobuf 字段 | 单位和含义 |
|---|---|---|
| `ecoflow_battery_charge_limit_percent` | `cms_max_chg_soc` | 充电上限（SOC，%） |
| `ecoflow_battery_discharge_limit_percent` | `cms_min_dsg_soc` | 放电下限（SOC，%） |
| `ecoflow_battery_charge_state` | `bms_chg_dsg_state` | 电池状态。0 空闲，1 放电，2 充电 |
| `ecoflow_ac_output_frequency_hertz` | `ac_out_freq` | AC 输出频率（Hz） |
| `ecoflow_ac_charging_limit_watts` | `plug_in_info_ac_in_chg_pow_max` | AC 充电功率上限（W） |
| `ecoflow_usb_a1_output_power_watts` | `pow_get_qcusb1` | USB-A 1 输出功率绝对值（W） |
| `ecoflow_usb_a2_output_power_watts` | `pow_get_qcusb2` | USB-A 2 输出功率绝对值（W） |
| `ecoflow_usb_c1_output_power_watts` | `pow_get_typec1` | USB-C 1 输出功率绝对值（W） |
| `ecoflow_usb_c2_output_power_watts` | `pow_get_typec2` | USB-C 2 输出功率绝对值（W） |
| `ecoflow_dc_12v_output_power_watts` | `pow_get_12v` | 12 V 直流输出功率绝对值（W） |
| `ecoflow_solar_input_connected` | `plug_in_info_pv_flag` | 光伏输入接入标志（0/1） |
| `ecoflow_solar_input_current_limit_amperes` | `plug_in_info_pv_dc_amp_max` | 光伏输入电流上限（A） |
| `ecoflow_backup_reserve_enabled` | `energy_backup_en` | 备用电量功能开关（0/1） |
| `ecoflow_backup_reserve_percent` | `energy_backup_start_soc` | 备用电量阈值（SOC，%） |
| `ecoflow_ac_always_on_enabled` | `ac_always_on_flag` | AC 常开设置（0/1） |
| `ecoflow_xboost_enabled` | `xboost_en` | X-Boost 开关（0/1） |
| `ecoflow_ups_alarm` | `ups_alram` | 原生 UPS 告警标志（0/1） |
| `ecoflow_bms_error_code` | `bms_err_code` | 显示帧上报的 BMS 错误码 |
| `ecoflow_pd_error_code` | `pd_err_code` | PD 错误码 |
| `ecoflow_mppt_error_code` | `mppt_err_code` | MPPT 错误码 |
| `ecoflow_inverter_error_code` | `llc_inv_err_code` | 逆变器错误码 |

### 运行帧 `254/22`（3 项）

[三台设备的实测](development/validation.md)中，只有 R651 上报了以下三项读数。其运行帧中标明的上报周期为 300 秒，超过默认的 120 秒有效期。即使 `probe_success=1`，以下三项读数也可能在两次上报之间暂时缺失。Exporter 等待下一次有效上报，不会用额定输出电压填补缺值。

| 指标 | Protobuf 字段 | 单位和含义 |
|---|---|---|
| `ecoflow_ac_output_voltage_volts` | `plug_in_info_ac_out_vol` | 上报的 AC 输出电压（V） |
| `ecoflow_pcs_ac_temperature_celsius` | `temp_pcs_ac` | 功率变换系统（PCS）交流侧温度（°C） |
| `ecoflow_pcs_dc_temperature_celsius` | `temp_pcs_dc` | PCS 直流侧温度（°C） |

## `/probe` 会话诊断

同一个设备会话内，MQTT 凭据刷新和重连会保留事件历史和诊断计数。空闲回收、更换账号或密码、进程重启后，新会话从头记录，尚未抓取的事件可能丢失。

### 采集诊断

| 指标 | 含义 |
|---|---|
| `probe_success` | 已连接并完成订阅，且 SOC 和 AC 标志均有效、未过期时为 1。AC 未接入（标志为 0）时也可就绪。 |
| `ecoflow_collection_state{state="…"}` | 当前阶段对应一条值为 1 的样本。参阅[状态和处理建议](troubleshooting.zh-CN.md)。 |
| `ecoflow_login_success` | App 登录状态，成功时为 1。 |
| `ecoflow_mqtt_connected` | 账号的 MQTT 连接正常时为 1。即使本设备订阅失败，该值也可为 1。 |
| `ecoflow_mqtt_subscribed` | MQTT 服务器已接受两项订阅时为 1。 |
| `ecoflow_last_success_timestamp_seconds` | 最近一次收到有效 SOC 或 AC 标志更新，且两项均未过期时的接收时间。首次成功前省略。仅更新功率或累计电量不会刷新此项。 |
| `ecoflow_consecutive_failures` | 上次成功取得核心读数以来的连续后台失败次数。仅数据过期不会增加计数。 |
| `ecoflow_last_failure_timestamp_seconds{reason="…"}` | 最近一次后台失败的时间和原因，恢复后仍可查看。 |
| `ecoflow_mqtt_last_rejection_code{operation="…"}` | 最近一次拒绝时的返回码。仅列出有返回码的被拒项目。`connect` 表示连接，`property` 表示实时上报订阅，`get_reply` 表示补读回复订阅。 |

### 连接尝试、消息和补读

登录、获取凭据、建立 MQTT 连接和重连的计数仅涵盖该设备会话在池期间发生的共享操作。后加入的设备可能在尝试次数为零时就已就绪，同一次重试也可能被多台设备计入。**请勿将这些计数跨设备求和。** 单台设备重新订阅不会增加 MQTT 重连计数。

| 指标 | 统计内容 |
|---|---|
| `ecoflow_login_attempts_total` | App 登录尝试次数。 |
| `ecoflow_certificate_refreshes_total` | 请求 MQTT 凭据的次数，含首次。 |
| `ecoflow_auth_errors_total` | 账号或 MQTT 认证、授权失败次数。 |
| `ecoflow_mqtt_connection_attempts_total` | MQTT 连接尝试总次数。 |
| `ecoflow_mqtt_reconnects_total` | 重连尝试次数，不含首次连接。 |
| `ecoflow_mqtt_reconnects_by_reason_total{reason="…"}` | 按上一次 MQTT 故障原因统计的重连尝试次数，合计等于 `ecoflow_mqtt_reconnects_total`。 |
| `ecoflow_mqtt_messages_total` | 该设备收到的 MQTT 消息总数。 |
| `ecoflow_live_messages_total` | 含设备字段且成功解码的非缓存消息数。 |
| `ecoflow_cached_messages_total` | MQTT 保留消息、云端快照和补读回复数。 |
| `ecoflow_decode_errors_total` | 解码错误数，包括过大或无法识别的消息。 |
| `ecoflow_read_requests_total{reason="…"}` | 按 `no_data` 或 `stale_data` 分组的补读尝试次数。 |
| `ecoflow_read_errors_total` | 补读请求未能进入本地 MQTT 发送队列的次数。 |

MQTT 重连原因包括 `connect_failed`、`connect_timeout`、`connect_rejected`、`subscription_failed`、`subscription_timeout`、`subscription_rejected`、`disconnected` 和 `internal_error`。最近一次后台失败原因还可能是 `login_failed` 或 `certification_failed`。

| 指标 | 含义 |
|---|---|
| `ecoflow_last_live_received_timestamp_seconds` | 上次收到可解码且含设备字段的实时消息的时间。 |
| `ecoflow_last_live_receive_age_seconds` | 距该消息的秒数。各个读数可能更早。 |
| `ecoflow_last_read_timestamp_seconds` | 最近一次尝试补读的时间。 |
| `ecoflow_last_read_reason{reason="…"}` | 最近一次触发原因的值为 1。首次尝试前省略此项及补读时间戳。 |

支持采集的设备订阅成功后，SOC 或 AC 标志缺失或无效时按 `no_data` 补读。SOC、AC 标志或曾经上报的 AC 输入或输出功率过期时按 `stale_data` 补读。同组有一项有效且未过期即可，从未上报的功率字段不触发补读。Exporter 仅按需发送只读 Protobuf GET。每次尝试后进入冷却期（`ECOFLOW_READ_COOLDOWN_SECONDS`，默认 30 秒），包括本地入队失败的情况。重连后继续遵守冷却期。同一连接中，某台设备的 GET 尚未收到服务器确认时，仅暂停该设备的后续补读。

## `/metrics` 版本和会话池

| 指标 | 含义 |
|---|---|
| `ecoflow_exporter_build_info` | 固定为 1，带 `version`、`revision` 和 `python_version` 标签。发布版本包含完整的提交 SHA。直接运行源码或构建时未指定 `VCS_REF` 通常显示 `revision="unknown"`。 |
| `ecoflow_exporter_account_sessions` | 活跃账号会话数，含等待重试的会话。 |
| `ecoflow_exporter_mqtt_connections` | 当前已连接 MQTT 的账号会话数。 |
| `ecoflow_exporter_sessions` | 会话池内当前的设备会话数。 |
| `ecoflow_exporter_sessions_created_total` | 进程启动以来创建的会话数。 |
| `ecoflow_exporter_sessions_reused_total` | 复用已有会话的请求数。 |
| `ecoflow_exporter_sessions_evicted_total` | 空闲超时被回收的会话数。 |
| `ecoflow_exporter_sessions_rejected_total` | 因会话池已满而被拒绝的请求数。 |

若仅有两台设备共用一条正常连接，应看到 `ecoflow_exporter_sessions=2`、`ecoflow_exporter_account_sessions=1`、`ecoflow_exporter_mqtt_connections=1`。会话池只输出汇总值，不附带账号或设备标签。要确认某台设备的两项订阅是否都已成功，请检查该设备 `/probe` 的 `ecoflow_mqtt_subscribed`。

单独抓取 `/metrics` 后，可用以下查询检查近期是否出现容量不足。

```promql
increase(ecoflow_exporter_sessions_rejected_total[5m]) > 0
```
