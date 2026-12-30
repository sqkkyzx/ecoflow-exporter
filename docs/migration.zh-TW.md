# 升級與遷移

[English](migration.md) · [简体中文](migration.zh-CN.md) · **繁體中文** · [返回首頁](../README.zh-TW.md)

[快速開始](../README.zh-TW.md)將 Compose 檔與映像固定為 **v0.8.0**。預設的 `latest` 隨 `main` 成功建置而更新，可能與發布版不同。先確認正在執行的版本，再依來源版本選擇步驟。

## 升級前

1. 在私有目錄中備份原映像標籤或摘要、Compose 檔、`.env`、採集設定和自行調整的儀表板或規則。保留現有 TLS 檔案。
2. 對照[部署方式](deployment.zh-TW.md)和[抓取設定](configuration.zh-TW.md)，核對綁定位址、連接埠、協議和憑證信任。Shell 中已匯出的變數優先於 `.env`。
3. 重新啟動會重置會話計數與最近的 AC 事件，期間發生的變化可能漏報。已寫入的歷史樣本仍保存在監控系統中。

使用 `latest` 等浮動標籤時，請在拉取前保留目前的映像，記錄執行中映像的實際倉庫摘要。v0.1.1 的 Compose 檔直接指定 `latest`。回退時請將舊檔案的 `image` 固定為已記錄的摘要，例如 `ghcr.io/sqkkyzx/ecoflow-exporter@sha256:<digest>`。

## 從 v0.7.0 升級到 v0.8.0

可沿用現有 Basic Auth 工作與[範例告警](../examples/ALERTS.md)。原有 8 項設備指標的名稱、單位與標籤保持不變。[新增的 50 項選用讀數](metrics.zh-TW.md#probe-選用讀數)不會觸發額外補讀。`probe_success` 仍依電量與 AC 接入旗標判斷設備是否就緒。

- **儲存與告警。** 計入各項讀數的可用性、距接收的秒數與接收時間戳後，每台設備最多增加 200 條時間序列。使用 `ecoflow_metric_available` 自訂告警時，請透過 `metric` 指定要檢查的讀數。AC 輸出電壓與變流器溫度可能在兩次上報之間過期，缺值時請留空。
- **目標別名。** 為保持歷史曲線連續，請保留現有標籤。新版[抓取範例](configuration.zh-TW.md)保留非空的 `instance`，為空時用 `device_name` 補上。兩者均有值時，exporter 的 `device` 標籤取自 `device_name`。多台設備共用同一位址時，請確認每台設備在工作內都有唯一的 `instance`。
- **儀表板。** 匯入 [v0.8.0 Grafana 儀表板](https://raw.githubusercontent.com/sqkkyzx/ecoflow-exporter/v0.8.0/examples/grafana.json)即可查看新增的電池與電芯面板。回退到 v0.7.0 後，這些面板將不再收到新讀數。

## 從 v0.6.0 升級到 v0.7.0

新增睿 RIVER 3（`R651`）支援，抓取方式與 `R655` 相同。可沿用現有 Basic Auth 任務、標籤與告警規則。新增設備時，在[抓取設定](configuration.zh-TW.md)中填寫完整 SN 與唯一別名。

查看 `ecoflow_device_info` 中的 `model="RIVER 3"`。功率可能早於原生 AC 接入旗標出現。等到 `probe_success=1` 再確認電量與 AC 狀態均有效且未過期。回退至 v0.6.0 後，`R651` 將停止即時採集與按需補讀。

## 從 v0.5.0 升級到 v0.6.0

沿用現有 Basic Auth 任務、SN、別名和告警規則。同一 exporter 程序內，API 主機、帳號與密碼均相同的設備改為共用一次雲端登入和一條 MQTT 連線。`ECOFLOW_MAX_SESSIONS` 仍依設備計數。更換密碼時，請為新舊設備會話並存預留名額，直至舊會話閒置回收。

**逐台檢查** `probe_success`。單台設備訂閱被拒或逾時時，其他設備仍可就緒。共用連線中斷時，使用該連線的所有設備都會清空即時讀數。重連後 AC 事件計數保留，下一次有效旗標重新建立配對基準。

在 `/metrics` 中比較 `ecoflow_exporter_sessions`（設備會話數）、`ecoflow_exporter_account_sessions`（帳號會話數，含等候重試）和 `ecoflow_exporter_mqtt_connections`（已連線的帳號會話數）。請勿跨設備加總 `/probe` 中的登入、取得憑據與連線嘗試次數，同一次操作可能在多台設備上計數。

新增的 `ECOFLOW_MQTT_CREDENTIAL_TTL_SECONDS` 預設為 `86400`。舊版 Compose 檔沿用 exporter 預設值。如需調整，請參照 [compose.yaml](../compose.yaml) 將此變數傳入容器。詳見[重連與 MQTT 憑據](configuration.zh-TW.md#重連與-mqtt-憑據)。

## 從 v0.4.0 升級到 v0.5.0

**從任一版本升級前，都請逐台核對 [SN 前綴](devices.zh-TW.md)。** v0.5.0 僅為 `R655` 和 `R654` 啟用即時採集與按需補讀，其中 `R654` 仍屬實驗性支援。受支援的設備可沿用 v0.4.0 的 Basic Auth 任務、標籤與規則。

如果前綴不受支援，或設備回報的產品 ID 與前綴衝突，升級前能看到的讀數可能消失。MQTT 訂閱成功後，`ecoflow_collection_state` 顯示 `unsupported_model` 或 `model_conflict`。Exporter 不輸出物理讀數，也不發送 GET 請求。此時可能同時出現 `up=1` 與 `probe_success=0`。此狀態持續兩分鐘後，[範例規則](../examples/ALERTS.md)可能觸發 `EcoFlowTelemetryUnavailable` 告警。

新增的 `ecoflow_device_info` 單獨提供型號與識別依據，原有序列的標籤不變。如需查看型號表，請在升級後手動匯入新版 [Grafana 儀表板](../examples/GRAFANA.md)。搭配 v0.4.0 使用時，型號表會留空。

## v0.2.0 與 v0.3.0 使用者還需檢查告警

可沿用現有 Basic Auth 任務，並依上文核對 v0.5.0 的設備相容性。v0.3.0 在 `/probe` 新增 `ecoflow_collection_state`，在 `/metrics` 新增 `ecoflow_exporter_build_info`。v0.4.0 增加選用的 AC 輸出累計電量 `ecoflow_ac_output_energy_wh`。即使核心資料仍有效，該讀數也可能回退或缺失。如果自訂告警比對所有 `ecoflow_metric_available` 序列，請限定需要監測的欄位。

## 從 v0.1.1 遷移到 Basic Auth

v0.1.1 使用 URL 傳遞憑據。自 v0.2.0 起，`/probe` 預設要求 Basic Auth。建議同時切換 exporter 與採集端。

1. 每個帳號單獨設定任務。從目標標籤移除 `account`、`password`，改用任務的 `basic_auth` 中的 `username` 和 `password`，也可使用憑據檔。刪除 `__param_account` 和 `__param_password` 規則。設定 `follow_redirects: false`。
2. 保留將 `sn` 複製到 `__param_sn` 的規則。從 `labeldrop` 移除 `sn`，刪除以 SN 覆寫 `instance` 的規則。將 `instance` 設為唯一別名並複製到 `__param_device_name`。先前依 `instance` 比對序號的面板和規則改查 `sn`。
3. 更新 [Compose 檔](../compose.yaml)。預設連接埠綁定至回環位址。跨主機部署需明確選擇採集端可達的位址，並保護傳輸鏈路。HTTP 會以明文傳輸 Basic Auth 憑據。

**分步遷移。** 如果必須先升級 exporter，可在新版部署中臨時設定 `EXPORTER_ALLOW_LEGACY_QUERY=true`。舊版 Compose 檔不會轉送該開關。單次請求不能混用 URL 憑據和認證請求標頭。此開關獨立於 TLS。重新載入採集設定，確認目標 URL 僅保留 SN 等參數，已無帳號和密碼，然後設定 `EXPORTER_ALLOW_LEGACY_QUERY=false` 並重建 exporter。歷史標籤與存取日誌不會自動清除。

## 套用並驗證 v0.8.0

在部署目錄的 `.env` 中更新 `EXPORTER_IMAGE` 一行，保留其他設定。在 Compose 目錄執行命令。

```dotenv
EXPORTER_IMAGE=ghcr.io/sqkkyzx/ecoflow-exporter:v0.8.0
```

下列每條命令都需沿用原來的專案名稱和 Compose 檔案組合。原部署使用 [HTTPS 覆蓋檔](../compose.https.yaml)時，請將下方所有 `docker compose` 換成 `docker compose -f compose.yaml -f compose.https.yaml`。如果未指定 `EXPORTER_TLS_ENABLED`，漏掉覆蓋檔會使服務切回 HTTP。

```sh
docker compose config --quiet
docker compose pull ecoflow-exporter
docker compose up -d --wait ecoflow-exporter
docker compose ps
```

如有變動，重新載入採集設定。在 `/metrics` 檢查 `ecoflow_exporter_build_info` 中的 `version="0.8.0"`，再依各設備實際的 `job` 與 `instance` 逐台查詢。受支援設備的電池電量與 AC 狀態均有效且未過期時，以下兩項應都回傳 `1`。

```promql
up{job="ecoflow",instance="home-ups"}
```

```promql
probe_success{job="ecoflow",instance="home-ups"}
```

另查 `model`、`series` 與 `identification`。Exporter 在登入前就可以透過 SN 推測型號，僅憑這筆指標無法確認已採集到即時資料。

```promql
ecoflow_device_info{job="ecoflow",instance="home-ups"}
```

未通過時參閱[故障排查](troubleshooting.zh-TW.md)。如需回退，同時還原原映像參照、配套的 Compose 檔與採集設定，重建服務並重新載入採集端。退回 v0.1.1 會重新引入 URL 暴露憑據的風險。
