# 支援的設備

[English](devices.md) · [简体中文](devices.zh-CN.md) · **繁體中文** · [返回首頁](../README.zh-TW.md)

## 核對 SN 前綴

先在 EcoFlow App 核對設備型號、序號（SN）與帳號區域。下表的前綴用來判斷相容性。在[採集端](configuration.zh-TW.md)仍需逐台填寫完整 SN，exporter 不會自動列出帳號下的設備。

| SN 前綴 | 推測型號 | 系列 | v0.8.0 即時讀數與按需補讀 |
|---|---|---|---|
| `R655` | RIVER 3 UPS | RIVER 3 | 啟用。中國區實機已讀到電池電量、AC 旗標、功率與 AC 輸出累計電量。 |
| `R651` | RIVER 3 | RIVER 3 | 啟用。中國區一台睿 RIVER 3 已回報電池電量、原生 AC 接入旗標、功率與 AC 輸出累計電量。 |
| `R654` | RIVER 3 | RIVER 3 | 實驗性啟用。尚未透過實機確認回報格式是否相容。 |
| `R631` | RIVER 3 Plus | RIVER 3 | 僅識別 |
| `R331` | DELTA 2 | DELTA 2 | 僅識別 |
| `R62` | RIVER 2 Pro | RIVER 2 | 僅識別 |
| 其他 | 初始為 `unknown` | 初始為 `unknown` | 僅識別 |

在 6 分鐘實測中，兩台 `R655` 各回報了 55 項讀數，一台 `R651` 回報了 58 項。多出的三項是 AC 輸出電壓與變流器兩側的溫度，可能在兩次回報之間過期。請[逐項檢查可用性](metrics.zh-TW.md)。

設備需要透過 Wi-Fi 連網，且採集帳號在 App 中可以存取它。不同韌體和地區的表現可能不同。建議退出手機 App 後，持續觀察 `probe_success` 和[各欄位的接收時間](metrics.zh-TW.md)。長時間無人值守的穩定性，以及 AC 旗標與實際停電的對應關係仍需驗證。詳見[實測記錄](development/validation.md)。

## 查看型號識別結果

自 v0.5.0 起，`/probe` 為每個目標輸出一筆 `ecoflow_device_info`。Exporter 會先檢查設定的 SN 前綴，因此登入雲端前也可能顯示型號。數值 `1` 只表示存在這筆設備資訊。若要確認電池電量和 AC 狀態是否有效且未過期，請查 `probe_success`。

```promql
ecoflow_device_info{job="ecoflow",instance="home-ups"}
```

以下是採集端加入 `job`、`instance` 與 `sn` 前的範例，`device` 為自訂別名。

```text
ecoflow_device_info{device="home-ups",identification="sn_prefix",model="RIVER 3 UPS",series="RIVER 3"} 1.0
```

| `identification` | 含義 |
|---|---|
| `sn_prefix` | 由設定的 SN 前綴推測。 |
| `sn_and_product_id` | 設備回報的產品 ID 與前綴相符。 |
| `product_id` | 只識別到產品 ID，仍不啟用即時讀數。 |
| `unknown` | 暫無足夠資訊。 |
| `conflict` | 已知資訊互相矛盾，型號與系列都變為 `unknown`。 |

Exporter 將 `R655`、`R651` 與 `R654` 都對應到產品 ID `17665`。該 ID 可以佐證設備屬於 RIVER 3 系列，區分 UPS 子型號仍需依靠 SN 前綴。

訂閱後出現 `unsupported_model` 或 `model_conflict` 時，`probe_success=0`，不輸出物理讀數，也不發送 GET 請求。發生衝突還會清空即時讀數並中止 AC 事件配對。請核對 App 中的設備和 SN。MQTT 重連不會消除衝突，狀態會保留至設備會話回收。

[升級遷移](migration.zh-TW.md) · [故障排查](troubleshooting.zh-TW.md) · [選用的 Mac 探測工具](../probe/ecoflow-wifi-cloud-probe/README.md)
