# 故障排查

[English](troubleshooting.md) · [简体中文](troubleshooting.zh-CN.md) · **繁體中文** · [返回首頁](../README.zh-TW.md)

先選定一個目標，將 `ecoflow` 和 `home-ups` 換成實際的工作名和實例別名。按順序在 Prometheus 或 VictoriaMetrics 中執行查詢。

分享診斷資訊時，只提供版本、時間、狀態和已遮蔽敏感資訊的錯誤碼。請移除憑據、權杖、完整 SN、抓取 URL 和原始訊息。目標設定請參閱[設定說明](configuration.zh-TW.md)。

## 1. 採集端能否抓取目標？

```promql
up{job="ecoflow",instance="home-ups"}
```

- **1** 表示抓取成功。繼續第 2 步。
- **0** 表示抓取失敗。查看目標的最近一次錯誤，對照下表檢查 HTTP 狀態。
- **查不到序列**表示沒有符合條件的目標。核對資料來源、工作名、實例別名和採集端生效的設定。確認設備工作抓取 `/probe`，並保留目標標籤 `sn`。可用以下查詢檢查是否已連續五分鐘沒有抓取狀態。

```promql
absent_over_time(up{job="ecoflow",instance="home-ups"}[5m])
```

**沒有 HTTP 回應時**，請從採集端所在網路檢查 exporter 位址、連接埠、協議和 `/healthz`。主機綁定 `127.0.0.1` 時只接受本機連線。使用 HTTPS 時，檢查憑證有效期、受信任的 CA 及憑證 SAN 中的名稱。請保持憑證驗證開啟。參閱[部署說明](deployment.zh-TW.md)。

| HTTP 結果 | 排查方法 |
|---|---|
| `/probe` 回傳 200 | 請求已被接受。即使 HTTP 狀態為 200，也要查看 `probe_success`。 |
| 400 | 檢查 SN、地區、帳號格式和別名。`sn` 只能傳一次，其他可選參數為 `device_name` 和 `api_host`。移除重複參數、未知參數和 URL 中的憑據。參閱[遷移說明](migration.zh-TW.md)。 |
| 401 | 只傳送一個有效的 Basic 認證請求標頭。使用者名稱填寫帳號，密碼填寫 App 密碼。確認代理轉發 `Authorization`。請求標頭缺少、重複或格式錯誤時，exporter 在雲端登入前就會拒絕請求。 |
| 404 | 檢查路徑和反向代理的重寫規則。設備路徑為 `/probe`，末尾不帶斜線。 |
| 414 | 請求 URI 過長。請檢查重標記規則，移除多餘參數。 |
| `/probe` 回傳 503 | `session pool full` 請按下文檢查容量。`exporter stopping` 請等待 `/healthz` 恢復。`probe unavailable` 請在 exporter 日誌中檢查會話啟動或探測錯誤。 |
| `/healthz` 回傳 503 | 服務正在停止。檢查容器狀態和啟動日誌。 |
| `/readyz` 回傳 503 | 尚無就緒會話。確認已開始抓取設備，再按下文逐台排查。此端點只需一台設備就緒便會回傳 200。 |

**僅新目標抓取失敗時**，請在 `/metrics` 查看 `ecoflow_exporter_sessions` 和 `ecoflow_exporter_sessions_rejected_total`。將會話數與 `ECOFLOW_MAX_SESSIONS`（預設 16）比較。密碼變更後，在舊會話過期前需要額外名額。請等待閒置會話回收，或按目標數量調整容量。`ECOFLOW_SESSION_TTL_SECONDS`（預設 300）應明顯大於抓取間隔，避免重複登入和事件歷史遺失。

## 2. 核心讀數是否就緒？

```promql
probe_success{job="ecoflow",instance="home-ups"}
```

**1** 表示電量和 AC 旗標都有效且未過期。若缺少可選讀數，轉至第 4 步。**0** 表示尚未滿足所有就緒條件。剛啟動時可以等待幾輪抓取，再檢查狀態。若 `up=1` 卻查不到該序列，確認選中的是設備工作，並檢查是否有指標過濾規則移除了 `probe_success`。

## 3. 採集停在哪個階段？

```promql
ecoflow_collection_state{job="ecoflow",instance="home-ups"} == 1
```

查看目前的 `state` 標籤。若要找出全部未就緒設備，使用 `ecoflow_collection_state{job="ecoflow",state!="ready"} == 1`。

| 狀態 | 含義和處理建議 |
|---|---|
| `starting`、`login`、`certification` | 依次表示正在啟動會話、登入或取得 MQTT 憑據。若持續停留，請按[指標參考](metrics.zh-TW.md)檢查登入和取得憑據的嘗試次數。 |
| `connecting`、`subscribing` | 正在連線 MQTT 或等待訂閱確認。若反覆出現，請檢查對外網路連線。 |
| `login_failed` | 檢查地區、帳號和 App 密碼。查看日誌中的 DNS、TLS、逾時、HTTP 狀態或 API 拒絕資訊。認證失敗後預設延遲重試。 |
| `certification_failed` | 已登入，但未取得 MQTT 憑據。檢查 API 連通性和帳號權限。 |
| `connect_failed`、`connect_timeout` | MQTT 連線失敗或逾時。請檢查 DNS、到 MQTT 伺服器的出站 TLS 連線、本機時間和受信任的根憑證。 |
| `connect_rejected` | MQTT 伺服器拒絕連線。查看 `operation="connect"` 的回傳碼。 |
| `subscription_failed`、`subscription_timeout` | 未能送出訂閱請求、完成訂閱前斷線，或未及時收到訂閱確認。請檢查同帳號其他設備是否仍就緒。 |
| `subscription_rejected` | 先確認哪一項訂閱被拒絕，再核對地區、SN 及帳號對設備的存取權限。不能僅憑訂閱被拒就認定密碼錯誤。 |
| `unsupported_model` | 已訂閱，但設定的 SN 前綴不支援採集讀數。請核對[設備型號表](devices.zh-TW.md)。僅憑產品 ID 無法啟用採集。 |
| `model_conflict` | 已知的型號資訊相互矛盾。請核對設備 SN 並修正目標設定錯誤。MQTT 重連不會清除衝突，該狀態保留到設備會話回收。 |
| `waiting_data`、`no_data` | 尚未收到可解碼的即時欄位。超過 `ECOFLOW_STALE_SECONDS` 後轉為 `no_data`。請檢查設備 Wi-Fi，並對比即時訊息和快取回覆。兩種狀態都無法證明設備已離線。 |
| `incomplete_data`、`stale_data` | 核心欄位缺少、無效或已有讀數過期。按第 4 步找出具體欄位。 |
| `disconnected` | 訂閱成功後 MQTT 斷線。查看重連嘗試次數並等待新的即時上報。 |
| `internal_error` | 記錄版本和已遮蔽敏感資訊的錯誤類型，檢查下次嘗試能否恢復。 |
| `ready` | 兩個核心欄位均可用。AC 旗標為 0 也是有效讀數。 |

被拒絕時，可用以下查詢檢查具體操作和回傳碼。

```promql
ecoflow_mqtt_last_rejection_code{job="ecoflow",instance="home-ups"}
```

`property` 表示即時上報訂閱。`get_reply` 的回傳碼為 128 表示補讀回覆訂閱被拒絕。故障恢復後仍可能保留拒絕碼或 `ecoflow_last_failure_timestamp_seconds`。請結合目前狀態和 `ecoflow_last_success_timestamp_seconds` 判斷故障是否仍在持續。

### 只有一台設備異常，還是整個帳號異常？

- **單台設備異常。** 若共用連線的其他設備仍就緒，請核對異常設備的 SN 與存取權限。訂閱遭拒後，該設備等待 `ECOFLOW_AUTH_RETRY_SECONDS`（預設 300 秒）再訂閱。訂閱逾時或請求未能進入本機佇列時，該設備單獨退避重試。設備停止回報時，補讀冷卻時間也單獨計算。
- **所有設備異常。** 若伺服器明確拒絕該連線上所有使用中設備的訂閱，exporter 會依認證冷卻時間更新 MQTT 憑據並重連。若 `connect_rejected` 的回傳碼為 134 或 135，會優先用現有登入權杖取得新憑據。詳見[憑據與重試設定](configuration.zh-TW.md#重連與-mqtt-憑據)。共用連線中斷會清除該連線上所有設備的即時讀數，重連後需等待新回報。

### 因型號問題無法採集時

自 **v0.5.0** 起，`unsupported_model` 和 `model_conflict` 均會導致 `probe_success=0`。Exporter 會省略物理讀數並停止傳送 GET。請查看 `ecoflow_device_info` 的 `identification` 標籤，確認識別依據。

```promql
ecoflow_device_info{job="ecoflow",instance="home-ups"}
```

若型號查詢沒有結果，請在 `/metrics` 查看 `ecoflow_exporter_build_info`。**v0.4.0** 不提供型號指標和這兩種狀態。若使用 **v0.5.0** 或更新版本，請確認採集端保留了此指標，且選中了正確的設備抓取工作。

## 4. 缺少哪個欄位？

```promql
ecoflow_metric_available{job="ecoflow",instance="home-ups"} == 0
```

```promql
ecoflow_metric_age_seconds{job="ecoflow",instance="home-ups"}
```

| 現象 | 下一步檢查 |
|---|---|
| 某個欄位沒有接收時間 | 目前會話中缺少帶有有效時間戳的讀數。檢查 `ecoflow_live_messages_total`、`ecoflow_cached_messages_total` 和 `ecoflow_decode_errors_total`。僅有補讀回覆無法刷新讀數。 |
| 距上次接收已超過有效期 | 檢查哪個欄位停止更新，以及 `ecoflow_read_requests_total` 和 `ecoflow_read_errors_total` 是否增加。請考慮冷卻期。請求成功入隊無法確認即時資料已回傳。 |
| 懷疑 AC 斷開 | 檢查 `ecoflow_ac_connected` 和 `metric="ac_connected"` 的可用性。輸入功率為零、電壓為零或 MQTT 斷線均無法證明停電。 |
| 短暫中斷沒有時長 | 查看 [AC 事件計數](metrics.zh-TW.md)。缺少狀態變化或有效上報不連續時，可能無法配對。時長未知時請留空。 |
| 累計電量為空或觸發自訂告警 | 檢查 `metric="ac_output_energy_wh"`。累計電量為可選欄位。請將核心讀數告警限定在 `battery_soc_percent` 和 `ac_connected`。 |
| 查詢有結果，但 Grafana 面板為空 | 檢查選中的工作和實例、別名是否唯一、是否保留 `sn` 標籤，以及是否有多個採集副本產生重複序列。參閱[儀表板說明](../examples/GRAFANA.md)。 |
