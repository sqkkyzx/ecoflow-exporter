# 指標參考

[English](metrics.md) · [简体中文](metrics.zh-CN.md) · **繁體中文** · [返回首頁](../README.zh-TW.md)

本文適用於 **v0.6.0**。用 `up` 檢查抓取是否成功，用 `probe_success` 檢查設備是否就緒，再用 `ecoflow_metric_available` 檢查單項讀數。檢查失敗時請參閱[故障排查](troubleshooting.zh-TW.md)。

## 端點和標籤

| GET 路徑 | 回傳 200 的含義 |
|---|---|
| `/probe` | Exporter 已接受單台設備的請求。雲端登入或資料採集可能仍在進行或已經失敗。請在設備抓取工作中使用 Basic 認證。 |
| `/metrics` | 可以取得版本和會話池統計。請另建不帶設備憑據的抓取工作，此端點不會觸發登入。 |
| `/healthz` | 服務正在運作。Docker 使用此端點檢查存活狀態。 |
| `/readyz` | 至少一個設備會話已就緒。其他設備仍可能缺少讀數。 |
| `/` | 列出可用路徑。 |

`/probe` 的每個樣本都帶有 `device` 標籤，值取自 `device_name`，預設為 `river3`。[採集端](configuration.zh-TW.md) 加入 `job`、`instance` 和 `sn` 標籤並生成 `up`。原始回應不含 SN。請為每個目標設定不同的別名。下文查詢假定 `job="ecoflow"`。

以 `_total` 結尾的指標為計數器（Counter），其餘 exporter 指標為量測值（Gauge）。時間戳以 exporter 主機的 Unix 秒為單位，反映本機觀測時間，可能與設備採樣時間不同。

## `/probe` 設備型號識別

每次 `/probe` 回應都包含一條 `ecoflow_device_info`，值固定為 1，登入前也會顯示。`model` 和 `series` 標籤表示推測的型號和系列。`identification` 表示識別依據，取值為 `sn_prefix`、`product_id`、`sn_and_product_id`、`unknown` 或 `conflict`。

```promql
ecoflow_device_info{job="ecoflow"}
```

若能看到型號卻沒有讀數，請檢查[設備支援範圍](devices.zh-TW.md)。訂閱後處於 `unsupported_model` 或 `model_conflict` 狀態時，不輸出物理讀數，不傳送按需 GET，且 `probe_success=0`。**v0.4.0** 沒有這個指標和這兩種狀態，參閱[升級說明](migration.zh-TW.md)。

## `/probe` 設備讀數

| 指標 | 單位和含義 |
|---|---|
| `ecoflow_battery_soc_percent` | 電池電量（SOC），範圍 0–100%。 |
| `ecoflow_ac_connected` | 原生 AC 充電器接入旗標。1 表示已接入，0 表示未接入。請用實機核對該旗標與市電狀態的對應關係。 |
| `ecoflow_ac_input_power_watts` | AC 瞬時輸入功率，單位 W。 |
| `ecoflow_ac_output_power_watts` | AC 輸出功率絕對值，單位 W。 |
| `ecoflow_ac_output_energy_wh` | 設備上報的 AC 端向負載輸出的累計電量，單位 Wh。 |
| `ecoflow_total_input_power_watts` | 總輸入功率，單位 W。 |
| `ecoflow_total_output_power_watts` | 總輸出功率絕對值，單位 W。 |
| `ecoflow_solar_input_power_watts` | 太陽能輸入功率，單位 W。 |

### 常用檢查

| 查詢 | 含義 |
|---|---|
| `ecoflow_battery_soc_percent{job="ecoflow",sn="YOUR_DEVICE_SN"}` | 按 SN 查看單台設備的電量。請在本機替換佔位符。 |
| `ecoflow_battery_soc_percent{job="ecoflow"} < 30` | 電量偏低。[範例規則](../examples/ALERTS.md)還會檢查是否低於 10%。 |
| `ecoflow_ac_connected{job="ecoflow"} == 0` | 設備回報 AC 未接入。 |
| `ecoflow_metric_available{job="ecoflow",metric="ac_connected"} == 0` | AC 旗標未知或過期。請另外設定資料缺失告警。 |

### 資料有效期

每個欄位從上次收到即時上報起單獨計時。預設 `ECOFLOW_STALE_SECONDS=120`，滿 120 秒仍有效，超過後省略對應讀數。斷線會清除即時讀數。明確上報的零值會保留，缺值時不補零。MQTT 保留訊息、`get_reply`、雲端快照和重複抓取均不會刷新欄位。

`metric` 標籤的值為去掉 `ecoflow_` 前綴的欄位名，例如 `ac_connected`。

| 指標 | 含義 |
|---|---|
| `ecoflow_metric_available{metric="…"}` | 訂閱有效、讀數有效且未過期時為 1，否則為 0。 |
| `ecoflow_metric_age_seconds{metric="…"}` | 距上次接收的秒數。讀數過期後仍可能顯示。 |
| `ecoflow_metric_last_received_timestamp_seconds{metric="…"}` | 所選有效讀數的接收時間。缺少有效讀數時，兩項時間指標均省略。 |
| `ecoflow_telemetry_available` | 至少有一項讀數可用時為 1，只有功率資料也滿足條件。 |

### AC 輸出累計電量

[兩台 R655 的實測](development/validation.md)顯示，每增加 1 約為 1 Wh。Exporter 原樣顯示設備讀數，包括數值回落。累計起點和重設條件未知。請勿對該 Gauge 使用 `increase()`，也不能直接用它計算所選時段的用電量、市電費用或 UPS 自身損耗。此項缺少或過期不會觸發補讀，也不影響 `probe_success`。

用即時查詢將最新讀數換算為度（kWh），可另行檢查可用性。

```promql
ecoflow_ac_output_energy_wh{job="ecoflow"} / 1000
```

```promql
ecoflow_metric_available{job="ecoflow",metric="ac_output_energy_wh"}
```

### AC 事件

| 指標 | 含義 |
|---|---|
| `ecoflow_ac_outages_total` | 觀測到 AC 旗標從 1 變為 0 的次數。 |
| `ecoflow_ac_restores_total` | 觀測到旗標從 0 變為 1 的次數。 |
| `ecoflow_ac_last_outage_timestamp_seconds` | 最近一次收到斷開事件的時間。 |
| `ecoflow_ac_last_restore_timestamp_seconds` | 最近一次收到恢復事件的時間。 |
| `ecoflow_ac_last_outage_duration_seconds` | 最近一對連續觀測到的斷開和恢復之間的秒數，以單調時鐘計時。新的斷開會清除上一次時長。 |

第一個有效旗標只建立基準。啟動時旗標為 0，之後變為 1，會計入一次恢復，但中斷時長未知。重複上報相同有效旗標可以維持連續性。斷線、旗標無效或過期、時鐘回撥都會打斷連續性。缺少時長時，請勿直接將最近兩個事件的時間戳相減。

兩次抓取之間如連續觀測到 `1 → 0 → 1`，兩個計數器各增加 1。雲端未送達的變化無法計入。樣本充足時，可用以下查詢檢查近期中斷。

```promql
increase(ecoflow_ac_outages_total{job="ecoflow"}[2m]) > 0
```

## `/probe` 會話診斷

同一個設備會話內，MQTT 憑據更新與重連會保留事件歷史和診斷計數。閒置回收、更換帳號或密碼、程序重啟後，新會話從頭記錄，尚未抓取的事件可能遺失。

### 採集診斷

| 指標 | 含義 |
|---|---|
| `probe_success` | 已連線並完成訂閱，且 SOC 和 AC 旗標均有效、未過期時為 1。AC 未接入（旗標為 0）時也可就緒。 |
| `ecoflow_collection_state{state="…"}` | 目前階段對應一條值為 1 的樣本。參閱[狀態和處理建議](troubleshooting.zh-TW.md)。 |
| `ecoflow_login_success` | App 登入狀態，成功時為 1。 |
| `ecoflow_mqtt_connected` | 帳號的 MQTT 連線正常時為 1。即使這台設備訂閱失敗，該值也可為 1。 |
| `ecoflow_mqtt_subscribed` | MQTT 伺服器已接受兩項訂閱時為 1。 |
| `ecoflow_last_success_timestamp_seconds` | 最近一次收到有效 SOC 或 AC 旗標更新，且兩項均未過期時的接收時間。首次成功前省略。僅更新功率或累計電量不會刷新此項。 |
| `ecoflow_consecutive_failures` | 上次成功取得核心讀數以來的連續背景失敗次數。僅資料過期不會增加計數。 |
| `ecoflow_last_failure_timestamp_seconds{reason="…"}` | 最近一次背景失敗的時間和原因，恢復後仍可查看。 |
| `ecoflow_mqtt_last_rejection_code{operation="…"}` | 最近一次拒絕時的回傳碼。僅列出有回傳碼的被拒項目。`connect` 表示連線，`property` 表示即時上報訂閱，`get_reply` 表示補讀回覆訂閱。 |

### 連線嘗試、訊息和補讀

登入、取得憑據、建立 MQTT 連線與重連的計數僅涵蓋該設備會話在池期間發生的共用操作。後加入的設備可能在嘗試次數為零時就已就緒，同一次重試也可能被多台設備計入。**請勿將這些計數跨設備加總。** 單台設備重新訂閱不會增加 MQTT 重連計數。

| 指標 | 統計內容 |
|---|---|
| `ecoflow_login_attempts_total` | App 登入嘗試次數。 |
| `ecoflow_certificate_refreshes_total` | 請求 MQTT 憑據的次數，含首次。 |
| `ecoflow_auth_errors_total` | 帳號或 MQTT 認證、授權失敗次數。 |
| `ecoflow_mqtt_connection_attempts_total` | MQTT 連線嘗試總次數。 |
| `ecoflow_mqtt_reconnects_total` | 重連嘗試次數，不含首次連線。 |
| `ecoflow_mqtt_reconnects_by_reason_total{reason="…"}` | 按上一次 MQTT 故障原因統計的重連嘗試次數，合計等於 `ecoflow_mqtt_reconnects_total`。 |
| `ecoflow_mqtt_messages_total` | 該設備收到的 MQTT 訊息總數。 |
| `ecoflow_live_messages_total` | 含設備欄位且成功解碼的非快取訊息數。 |
| `ecoflow_cached_messages_total` | MQTT 保留訊息、雲端快照和補讀回覆數。 |
| `ecoflow_decode_errors_total` | 解碼錯誤數，包括過大或無法識別的訊息。 |
| `ecoflow_read_requests_total{reason="…"}` | 按 `no_data` 或 `stale_data` 分組的補讀嘗試次數。 |
| `ecoflow_read_errors_total` | 補讀請求未能加入本機 MQTT 傳送佇列的次數。 |

MQTT 重連原因包括 `connect_failed`、`connect_timeout`、`connect_rejected`、`subscription_failed`、`subscription_timeout`、`subscription_rejected`、`disconnected` 和 `internal_error`。最近一次背景失敗原因還可能是 `login_failed` 或 `certification_failed`。

| 指標 | 含義 |
|---|---|
| `ecoflow_last_live_received_timestamp_seconds` | 上次收到可解碼且含設備欄位的即時訊息的時間。 |
| `ecoflow_last_live_receive_age_seconds` | 距該訊息的秒數。各個讀數可能更早。 |
| `ecoflow_last_read_timestamp_seconds` | 最近一次嘗試補讀的時間。 |
| `ecoflow_last_read_reason{reason="…"}` | 最近一次觸發原因的值為 1。首次嘗試前省略此項及補讀時間戳。 |

支援採集的設備訂閱成功後，SOC 或 AC 旗標缺少或無效時按 `no_data` 補讀。SOC、AC 旗標或曾經上報的 AC 輸入或輸出功率過期時按 `stale_data` 補讀。同組有一項有效且未過期即可，從未上報的功率欄位不觸發補讀。Exporter 僅按需傳送唯讀 Protobuf GET。每次嘗試後進入冷卻期（`ECOFLOW_READ_COOLDOWN_SECONDS`，預設 30 秒），包括本機入隊失敗的情況。重連後繼續遵守冷卻期。同一連線中，某台設備的 GET 尚未收到伺服器確認時，僅暫停該設備的後續補讀。

## `/metrics` 版本和會話池

| 指標 | 含義 |
|---|---|
| `ecoflow_exporter_build_info` | 固定為 1，帶 `version`、`revision` 和 `python_version` 標籤。發布版本包含完整的提交 SHA。直接執行原始碼或建置時未指定 `VCS_REF` 通常顯示 `revision="unknown"`。 |
| `ecoflow_exporter_account_sessions` | 活躍帳號會話數，含等候重試的會話。 |
| `ecoflow_exporter_mqtt_connections` | 目前已連線至 MQTT 的帳號會話數。 |
| `ecoflow_exporter_sessions` | 會話池內目前的設備會話數。 |
| `ecoflow_exporter_sessions_created_total` | 程序啟動以來建立的會話數。 |
| `ecoflow_exporter_sessions_reused_total` | 重用已有會話的請求數。 |
| `ecoflow_exporter_sessions_evicted_total` | 閒置逾時被回收的會話數。 |
| `ecoflow_exporter_sessions_rejected_total` | 因會話池已滿而被拒絕的請求數。 |

若僅有兩台設備共用一條正常連線，應看到 `ecoflow_exporter_sessions=2`、`ecoflow_exporter_account_sessions=1`、`ecoflow_exporter_mqtt_connections=1`。會話池僅輸出彙總值，不附帶帳號或設備標籤。若要確認某台設備的兩項訂閱是否均已成功，請檢查該設備 `/probe` 的 `ecoflow_mqtt_subscribed`。

單獨抓取 `/metrics` 後，可用以下查詢檢查近期是否出現容量不足。

```promql
increase(ecoflow_exporter_sessions_rejected_total[5m]) > 0
```
