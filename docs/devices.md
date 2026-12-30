# Device compatibility

**English** · [简体中文](devices.zh-CN.md) · [繁體中文](devices.zh-TW.md) · [Home](../README.md)

## Check your SN prefix

Check the model, serial number (SN) and account region in the EcoFlow app. Configure each device manually in the [scraper](configuration.md) using the full SN. The prefixes below are for checking compatibility. The exporter does not list devices in your account.

| SN prefix | Model hint | Series | Live readings and on-demand reads in v0.8.0 |
|---|---|---|---|
| `R655` | RIVER 3 UPS | RIVER 3 | Enabled. Battery charge, AC status, power and cumulative AC output energy observed on mainland China devices. |
| `R651` | RIVER 3 | RIVER 3 | Enabled. One mainland China device reported battery charge, the native AC input flag, power and cumulative AC output energy. |
| `R654` | RIVER 3 | RIVER 3 | Enabled experimentally. Compatibility has yet to be verified on hardware. |
| `R631` | RIVER 3 Plus | RIVER 3 | Identification only |
| `R331` | DELTA 2 | DELTA 2 | Identification only |
| `R62` | RIVER 2 Pro | RIVER 2 | Identification only |
| Other | `unknown` initially | `unknown` initially | Identification only |

During a six-minute test, each of two `R655` devices reported 55 distinct readings. One `R651` reported 58, including AC output voltage and two power converter temperatures. These three readings can expire between reports. See [individual availability](metrics.md) for how to check each value.

The device must be online through Wi-Fi and accessible to the configured app account. Results may vary by firmware or region. To check your own setup, close the phone app and monitor `probe_success` and the [age of each field](metrics.md) over time. Long unattended operation and the correspondence between the AC flag and actual mains outages still need verification. See the [test records](development/validation.md).

## Read the model information

Starting with v0.5.0, `/probe` reports one `ecoflow_device_info` series per target. A model can appear before cloud login because the exporter first checks the configured SN prefix. The value `1` means this metadata is present. Check `probe_success` separately for fresh battery charge and AC status.

```promql
ecoflow_device_info{job="ecoflow",instance="home-ups"}
```

Example before the scraper adds `job`, `instance` and `sn`. The `device` label holds your alias.

```text
ecoflow_device_info{device="home-ups",identification="sn_prefix",model="RIVER 3 UPS",series="RIVER 3"} 1.0
```

| `identification` | Meaning |
|---|---|
| `sn_prefix` | Inferred from the configured SN prefix. |
| `sn_and_product_id` | The product ID reported by the device agrees with the prefix. |
| `product_id` | Only the product ID is known. This alone cannot enable telemetry. |
| `unknown` | Insufficient information. |
| `conflict` | Known identifiers disagree. Model and series both become `unknown`. |

The exporter maps `R655`, `R651` and `R654` to product ID `17665`. This ID identifies the RIVER 3 family. The SN prefix distinguishes the UPS variant.

After subscription, `unsupported_model` and `model_conflict` both give `probe_success=0`. The exporter omits physical readings and sends no GET requests. A conflict clears live values and interrupts AC event pairing. Verify the SN and device in the app. The conflict persists through MQTT reconnects until the device session is recycled.

[Upgrading](migration.md) · [Troubleshooting](troubleshooting.md) · [Optional Mac probe](../probe/ecoflow-wifi-cloud-probe/README.md)
