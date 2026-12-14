# EcoFlow RIVER 3 UPS 最終落地方案

## 目標

在手機 App 不常駐、甚至完全退出時，持續取得中國區「睿 RIVER 3 UPS」的電量、AC 輸入和 AC 接入狀態，交給 vmagent，再由既有 VictoriaMetrics／Grafana／vmalert 告警。

## 最終架構

```text
RIVER 3 UPS（R655）
  → EcoFlow 中國區 App 雲端 MQTT（TLS）
  → ecoflow-exporter:9098/probe
  → vmagent
  → VictoriaMetrics / vmalert / 通知
```

Exporter 按目標配置指紋在進程內維持 MQTT 會話。相同配置在閒置期限內的後續 `/probe` 只續租並讀取一次快照，以同一時刻判斷 `probe_success` 和各項指標。新目標先使用過期會話釋出的名額。若仍滿載，回 HTTP 503 並增加 `ecoflow_exporter_sessions_rejected_total`。`/metrics` 提供會話池統計和建置資訊，不需要設備憑據。

## 採集診斷

`/probe` 透過 [採集狀態與歷史指標](../README.zh-TW.md#採集診斷) 區分登入、取得 MQTT 憑據、建立連線、訂閱和資料接收。連線與訂閱的拒絕碼分開記錄，日誌以 `property` 和 `get_reply` 區分訂閱項目，避免輸出完整 topic。每次重連按上一條 MQTT 連線結束的原因統計。重試過程中的 API 失敗獨立記錄，不會覆蓋待重連的原因。

核心讀數恢復時清零連續失敗次數，保留最近失敗原因和時間。只收到功率、快取或補讀回覆都不會推進最近成功時間。未收到上報、欄位缺失和資料過期時，設備是否在線仍未知。

## 按需補讀

Exporter 不採用固定每 60 秒請求。連線和訂閱成功後：

- 沒有任何有效非快取資料，發送一次空 Protobuf GET。
- 取有效來源中最新的 SOC，支援顯示封包、BMS 心跳和 CMS 心跳內的 `msg32_2_1.cms_batt_soc`。沒有 0–100% 的讀數，或原生 AC 旗標缺失或不為 0／1，視為缺資料並按冷卻時間補讀。
- 若電量、AC 旗標或曾收到的 AC 輸入／輸出功率沒有新鮮的有效候選值，按需補讀。從未上報的功率不觸發請求。
- 資料正常時不發送。
- 每次嘗試後預設等待 30 秒；get_reply、retained 和快取回覆不刷新即時欄位時間。

這個 GET 只含 `src`、`dest`、`seq`、`from`，沒有 `pdata`、`cmd_func`、`cmd_id` 或設備設定，不包含任何控制命令。

## 核心判斷

- AC 是否接入只使用 `plug_in_info_ac_charger_flag`。
- 不用 AC 輸入功率為 0、AC 電壓為 0 或輸出功率推導停電。
- 每個欄位獨立計算新鮮度；其他欄位更新不會刷新 AC flag。
- 過期、斷線或未訂閱時省略物理數值 series，另保留 `available`、`age`、連線和錯誤指標。
- AC 輸出功率用絕對值展示；原始方向不作市電判斷。

## AC 事件與告警

收到即時 property 時，在更新設備讀數的同一把鎖內處理 AC 旗標變化。兩個計數器分別累計 1 → 0、0 → 1，時間戳使用本機接收時間，時長以單調時鐘衡量。新中斷先清除舊時長。有效旗標間隔超過新鮮度門檻、時間倒序、無效旗標或 MQTT 斷線會中止配對。重連可延續同一設備會話的計數，但不會跨越失聯區間推算事件。

每次抓取同時取出事件摘要和即時讀數。設備會話回收或進程重啟後重新累計。只有送達的旗標變化可被記錄。[告警規則](../examples/ALERTS.md) 與 [儀表板](../examples/GRAFANA.md) 可獨立採用，均無須讓 exporter 取得監控系統的管理權限。

## 部署

v0.2.0 在 9098 提供服務。`EXPORTER_TLS_ENABLED=false` 使用 HTTP，`true` 由 exporter 在同一埠直接提供 HTTPS。由部署者選擇協議，服務不按來源地址自動判斷。宿主機對外綁定地址與傳輸協議分開設定。

[自簽工具](../scripts/generate_tls.py) 可從映像以 `--generate-tls` 單次執行，只產生伺服器憑證與私鑰。正式服務唯讀掛載憑證目錄。部署者自行決定採集端驗證方式，exporter 的 TLS 開關不影響採集端設定或 EcoFlow 雲端 API 和 MQTT 的信任設定。

[vmagent 配置](../vmagent.yml) 每個帳號一個 job。在 Basic Auth 的 `username` 和 `password` 直接填入帳號與 App 密碼，或用 `username_file` 和 `password_file` 讀檔。每台設備各設 `sn` 和 `instance`，採集端將它們複製為 `/probe` 的 `sn` 和 `device_name` 參數，保留原標籤供查詢。SN 在 URL 和指標中可見，舊的 URL 帳密模式預設關閉。Exporter 為各台設備分別建立會話，僅在記憶體中使用帳密登入與重連。請參照 [部署與遷移步驟](../README.md)。

部署檔未使用 privileged、host network、USB 或藍牙。

## 已知邊界

- 已實測目標是中國區 RIVER 3 UPS，SN 前綴 R655；R654 使用同一 schema，可配置嘗試。
- 官方 `iot-open` API 在中國區實測返回服務不可用；此方案使用 App 帳密登入和 App MQTT certification，不是官方 AK/SK API。
- RIVER 3 UPS 官方手冊沒有 Plus 的 USB-B／Power Manager 通訊路徑，因此沒有套用 RIVER 3 Plus 的 USB/NUT 方案。
- 已在臨時 Debian VM 驗證 Linux ARM64 與以 QEMU 執行的 AMD64 容器。未對真實設備做停復電驗收，未部署至使用者的 VM 或 CT。詳見[驗證記錄](../VALIDATION.md)。
