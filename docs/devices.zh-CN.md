# 支持的设备

[English](devices.md) · **简体中文** · [繁體中文](devices.zh-TW.md) · [返回首页](../README.zh-CN.md)

## 核对 SN 前缀

先在 EcoFlow App 核对设备型号、序列号（SN）和账号区域。下表的前缀用于判断兼容性。在[采集端](configuration.zh-CN.md)仍需逐台填写完整 SN，exporter 不会自动列出账号下的设备。

| SN 前缀 | 推测型号 | 系列 | v0.8.0 实时读数与按需补读 |
|---|---|---|---|
| `R655` | RIVER 3 UPS | RIVER 3 | 启用。中国区实机已读到电池电量、AC 标志、功率和 AC 输出累计电量。 |
| `R651` | RIVER 3 | RIVER 3 | 启用。中国区一台睿 RIVER 3 已上报电池电量、原生 AC 接入标志、功率和 AC 输出累计电量。 |
| `R654` | RIVER 3 | RIVER 3 | 试验性启用。尚未通过实机确认上报格式是否兼容。 |
| `R631` | RIVER 3 Plus | RIVER 3 | 仅识别 |
| `R331` | DELTA 2 | DELTA 2 | 仅识别 |
| `R62` | RIVER 2 Pro | RIVER 2 | 仅识别 |
| 其他 | 初始为 `unknown` | 初始为 `unknown` | 仅识别 |

在 6 分钟实测中，两台 `R655` 各上报了 55 项读数，一台 `R651` 上报了 58 项。多出的三项是 AC 输出电压和变流器两侧的温度，可能在两次上报之间过期。请[逐项检查可用性](metrics.zh-CN.md)。

设备需要通过 Wi-Fi 联网，且采集账号在 App 中可以访问它。不同固件和地区的表现可能不同。建议退出手机 App 后，持续观察 `probe_success` 和[各字段的接收时间](metrics.zh-CN.md)。长时间无人值守的稳定性，以及 AC 标志与实际停电的对应关系仍需验证。详见[实测记录](development/validation.md)。

## 查看型号识别结果

从 v0.5.0 起，`/probe` 为每个目标输出一条 `ecoflow_device_info`。Exporter 会先检查配置的 SN 前缀，因此登录云端前也可能显示型号。数值 `1` 只表示存在这条设备信息。要确认电池电量和 AC 状态是否有效且未过期，请查 `probe_success`。

```promql
ecoflow_device_info{job="ecoflow",instance="home-ups"}
```

以下是采集端添加 `job`、`instance` 和 `sn` 前的示例，`device` 为自定义别名。

```text
ecoflow_device_info{device="home-ups",identification="sn_prefix",model="RIVER 3 UPS",series="RIVER 3"} 1.0
```

| `identification` | 含义 |
|---|---|
| `sn_prefix` | 由配置的 SN 前缀推测。 |
| `sn_and_product_id` | 设备上报的产品 ID 与前缀相符。 |
| `product_id` | 只识别到产品 ID，仍不启用实时读数。 |
| `unknown` | 暂无足够信息。 |
| `conflict` | 已知信息相互矛盾，型号和系列都变为 `unknown`。 |

Exporter 将 `R655`、`R651` 和 `R654` 都映射到产品 ID `17665`。该 ID 可以佐证设备属于 RIVER 3 系列，区分 UPS 子型号仍需依靠 SN 前缀。

订阅后出现 `unsupported_model` 或 `model_conflict` 时，`probe_success=0`，不输出物理读数，也不发送 GET 请求。发生冲突还会清空实时读数并中止 AC 事件配对。请核对 App 中的设备和 SN。MQTT 重连不会消除冲突，状态会保留至设备会话回收。

[升级迁移](migration.zh-CN.md) · [故障排查](troubleshooting.zh-CN.md) · [可选 Mac 探测工具](../probe/ecoflow-wifi-cloud-probe/README.md)
