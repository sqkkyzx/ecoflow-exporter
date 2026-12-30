# 指標參考

[English](metrics.md) · [简体中文](metrics.zh-CN.md) · **繁體中文** · [返回首頁](../README.zh-TW.md)

本文適用於 **v0.8.0**。用 `up` 檢查抓取是否成功，用 `probe_success` 檢查設備是否就緒，再用 `ecoflow_metric_available` 檢查單項讀數。檢查失敗時請參閱[故障排查](troubleshooting.zh-TW.md)。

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

## `/probe` 選用讀數

v0.8.0 在原有 8 項設備讀數的基礎上新增 **50 項選用 Gauge**，每台設備最多可提供 58 項讀數。[欄位對照表](../ecoflow_exporter/measurements.py)只從下列各項對應的即時 Protobuf 封包取值。其他命令和 JSON 中的同名欄位不會更新這些讀數。不同設備可能只上報其中一部分。

各項讀數的可用性、接收時間和資料年齡獨立計算。欄位缺失或無效時，保留上次有效值及其原接收時間。該值過期後，省略讀數並將可用性設為 0。明確上報的零值仍然有效。告警應只檢查所需欄位。例如，可用以下查詢逐台檢查電池溫度是否可用。

```promql
ecoflow_metric_available{job="ecoflow",metric="battery_temperature_celsius"}
```

這些讀數可使 `ecoflow_telemetry_available` 變為 1。它們不會觸發額外補讀，不參與 `probe_success` 判斷，也不會單獨刷新 `ecoflow_last_success_timestamp_seconds`。AC 接入狀態仍然只看原生 AC 接入旗標。

### BMS 心跳封包 `32/50`（26 項）

Exporter 將 mV、mA、mAh 分別除以 1,000，換算為 V、A、Ah。Ah 表示電荷量，AC 輸出累計電量另以 Wh 表示。健康度估計值、循環次數和累計充放電容量均由 BMS 上報，計算方式和重設條件尚未驗證。故障、告警和保護狀態按原始數值輸出，不推斷代碼含義。

| 指標 | Protobuf 欄位 | 單位和含義 |
|---|---|---|
| `ecoflow_battery_voltage_volts` | `vol` | 電池組電壓（V） |
| `ecoflow_battery_current_amperes` | `amp` | 電池組電流（A），保留上報的正負號 |
| `ecoflow_battery_temperature_celsius` | `temp` | 電池溫度（°C） |
| `ecoflow_battery_cycles` | `cycles` | 上報的循環次數 |
| `ecoflow_battery_soh_percent` | `soh` | 電池健康度（SOH，%） |
| `ecoflow_battery_real_soh_percent` | `real_soh` | BMS 上報的 real SOH 估計值（%） |
| `ecoflow_battery_cycle_soh_percent` | `cycle_soh` | BMS 上報的循環健康度估計值（%） |
| `ecoflow_battery_design_capacity_ah` | `design_cap` | 設計容量（Ah） |
| `ecoflow_battery_full_capacity_ah` | `full_cap` | 滿充容量（Ah） |
| `ecoflow_battery_remaining_capacity_ah` | `remain_cap` | 剩餘容量（Ah） |
| `ecoflow_battery_charged_ah` | `accu_chg_cap` | 累計充入容量（Ah） |
| `ecoflow_battery_discharged_ah` | `accu_dsg_cap` | 累計放出容量（Ah） |
| `ecoflow_battery_input_power_watts` | `input_watts` | 電池輸入功率（W） |
| `ecoflow_battery_output_power_watts` | `output_watts` | 電池輸出功率（W） |
| `ecoflow_battery_cells_in_series` | `cell_series_num` | 串聯電芯數量 |
| `ecoflow_battery_cell_min_voltage_volts` | `min_cell_vol` | 最低電芯電壓（V） |
| `ecoflow_battery_cell_max_voltage_volts` | `max_cell_vol` | 最高電芯電壓（V） |
| `ecoflow_battery_cell_voltage_difference_volts` | `max_vol_diff` | 上報的電芯壓差（V） |
| `ecoflow_battery_cell_min_temperature_celsius` | `min_cell_temp` | 最低電芯溫度（°C） |
| `ecoflow_battery_cell_max_temperature_celsius` | `max_cell_temp` | 最高電芯溫度（°C） |
| `ecoflow_battery_balance_state` | `balance_state` | 電芯均衡狀態碼 |
| `ecoflow_battery_fault_code` | `bms_fault` | BMS 故障碼 |
| `ecoflow_battery_alarm_state_1` | `bms_alarm_state1` | BMS 告警狀態 1 |
| `ecoflow_battery_alarm_state_2` | `bms_alarm_state2` | BMS 告警狀態 2 |
| `ecoflow_battery_protection_state_1` | `bms_protect_state1` | BMS 保護狀態 1 |
| `ecoflow_battery_protection_state_2` | `bms_protect_state2` | BMS 保護狀態 2 |

### 顯示封包 `254/21`（21 項）

設定項目僅供讀取。開關值 1 表示啟用，0 表示關閉。UPS 告警旗標和各模組的錯誤碼保留設備上報的原值。

| 指標 | Protobuf 欄位 | 單位和含義 |
|---|---|---|
| `ecoflow_battery_charge_limit_percent` | `cms_max_chg_soc` | 充電上限（SOC，%） |
| `ecoflow_battery_discharge_limit_percent` | `cms_min_dsg_soc` | 放電下限（SOC，%） |
| `ecoflow_battery_charge_state` | `bms_chg_dsg_state` | 電池狀態。0 閒置，1 放電，2 充電 |
| `ecoflow_ac_output_frequency_hertz` | `ac_out_freq` | AC 輸出頻率（Hz） |
| `ecoflow_ac_charging_limit_watts` | `plug_in_info_ac_in_chg_pow_max` | AC 充電功率上限（W） |
| `ecoflow_usb_a1_output_power_watts` | `pow_get_qcusb1` | USB-A 1 輸出功率絕對值（W） |
| `ecoflow_usb_a2_output_power_watts` | `pow_get_qcusb2` | USB-A 2 輸出功率絕對值（W） |
| `ecoflow_usb_c1_output_power_watts` | `pow_get_typec1` | USB-C 1 輸出功率絕對值（W） |
| `ecoflow_usb_c2_output_power_watts` | `pow_get_typec2` | USB-C 2 輸出功率絕對值（W） |
| `ecoflow_dc_12v_output_power_watts` | `pow_get_12v` | 12 V 直流輸出功率絕對值（W） |
| `ecoflow_solar_input_connected` | `plug_in_info_pv_flag` | 光伏輸入接入旗標（0/1） |
| `ecoflow_solar_input_current_limit_amperes` | `plug_in_info_pv_dc_amp_max` | 光伏輸入電流上限（A） |
| `ecoflow_backup_reserve_enabled` | `energy_backup_en` | 備用電量功能開關（0/1） |
| `ecoflow_backup_reserve_percent` | `energy_backup_start_soc` | 備用電量門檻（SOC，%） |
| `ecoflow_ac_always_on_enabled` | `ac_always_on_flag` | AC 常開設定（0/1） |
| `ecoflow_xboost_enabled` | `xboost_en` | X-Boost 開關（0/1） |
| `ecoflow_ups_alarm` | `ups_alram` | 原生 UPS 告警旗標（0/1） |
| `ecoflow_bms_error_code` | `bms_err_code` | 顯示封包上報的 BMS 錯誤碼 |
| `ecoflow_pd_error_code` | `pd_err_code` | PD 錯誤碼 |
| `ecoflow_mppt_error_code` | `mppt_err_code` | MPPT 錯誤碼 |
| `ecoflow_inverter_error_code` | `llc_inv_err_code` | 逆變器錯誤碼 |

### 運行封包 `254/22`（3 項）

[三台設備的實測](development/validation.md)中，只有 R651 上報了以下三項讀數。其運行封包中標明的上報週期為 300 秒，超過預設的 120 秒有效期。即使 `probe_success=1`，以下三項讀數也可能在兩次上報之間暫時缺失。Exporter 等待下一次有效上報，不會用額定輸出電壓填補缺值。

| 指標 | Protobuf 欄位 | 單位和含義 |
|---|---|---|
| `ecoflow_ac_output_voltage_volts` | `plug_in_info_ac_out_vol` | 上報的 AC 輸出電壓（V） |
| `ecoflow_pcs_ac_temperature_celsius` | `temp_pcs_ac` | 功率轉換系統（PCS）交流側溫度（°C） |
| `ecoflow_pcs_dc_temperature_celsius` | `temp_pcs_dc` | PCS 直流側溫度（°C） |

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
