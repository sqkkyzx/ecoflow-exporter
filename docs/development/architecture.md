# 採集架構與設備會話

[exporter.py](../../exporter.py) 是根目錄的啟動入口，從 [ecoflow_exporter/](../../ecoflow_exporter/) 匯入服務模組。v0.6.0 在帳號層共用登入和 MQTT 連線。各版的實測範圍見[驗證記錄](validation.md)。

目標是在手機 App 完全退出時仍能監測中國區睿 RIVER 3 與 RIVER 3 UPS 的電量、AC 輸入功率與接入狀態。Exporter 在背景接收雲端上報，抓取端定期讀取快照。這兩個動作的頻率可以不同。

- **即時推送**　RIVER 3（R651）或 RIVER 3 UPS（R655）→ EcoFlow 中國區 App 雲端 MQTT（TLS）→ `Collector.receive` → `DeviceDecoder` → 欄位與 AC 事件。
- **抓取請求**　vmagent 或 Prometheus → exporter 的 `/probe` → `SessionPool.snapshot` → `render_metrics` → HTTP 回應。
- **儲存與告警**　vmagent → VictoriaMetrics → vmalert 與通知。Grafana 查詢 VictoriaMetrics。

## 從首次抓取到會話回收

1. [HTTP 服務](../../ecoflow_exporter/web.py) 解析請求，由 [Config.from_probe](../../ecoflow_exporter/config.py) 合併設備參數與服務設定。帳號及密碼由 Basic Auth 傳入，舊版 URL 帳密預設關閉。[抓取範例](../../vmagent.yml) 每個帳號一個 job，可直接設定帳密或由採集端讀取憑據檔。採集端將 `sn` 和 `instance` 分別複製為 `sn`、`device_name` 參數，保留原標籤。SN 會出現在抓取 URL 與入庫標籤中，exporter 不重複輸出 SN。
2. [SessionPool.get](../../ecoflow_exporter/sessions.py) 將各欄位以長度及內容編碼，使用進程內隨機金鑰計算兩種 HMAC-SHA256 指紋。API 主機、正規化的帳號和原樣密碼決定 [AccountSession](../../ecoflow_exporter/account.py)。再加上 SN 決定 [Collector](../../ecoflow_exporter/collector.py)。設備別名只套用到當次快照。兩種指紋均不對外顯示。
3. 首台設備啟動帳號執行緒。後續設備加入同一個帳號會話，各有獨立的解碼器、欄位、補讀及 AC 事件記錄。池鎖保護首次併發建立，啟動失敗只回收該次新增的設備。登入及訂閱可以晚於首次 HTTP 200 完成。後續抓取續租並讀取一份帶本機時間的快照，`probe_success` 和[設備指標](../../ecoflow_exporter/metrics.py) 共用這份資料。
4. 容量和閒置期限以設備計算。清理執行緒和首次抓取路徑都會以單調時鐘回收閒置設備，沒有名額時回 HTTP 503 並增加 `ecoflow_exporter_sessions_rejected_total`。更換密碼會改變兩種指紋，舊會話會保留至閒置回收。
5. 回收一台設備時即停止接收該設備的資料，由帳號執行緒退訂它的兩個主題。最後一台設備離開時停止帳號執行緒並關閉連線。停止服務時拒絕新會話，先通知所有執行緒，再於池鎖外共用預設 25 秒的等待期限。

`/healthz` 檢查進程存活。`/readyz` 檢查是否至少有一台設備就緒，不續租。`/metrics` 只提供池統計與[建置資訊](../../ecoflow_exporter/build_info.py)，不需要設備憑據，也不會建立會話。設備資料只從 `/probe` 取得。

## 登入、訂閱與失敗記錄

[帳號執行緒](../../ecoflow_exporter/account.py) 使用 [CloudAPI](../../ecoflow_exporter/cloud.py) 登入 App 並領取 MQTT 憑據。每次 [MQTT 連線](../../ecoflow_exporter/mqtt_session.py) 使用一個 Paho 用戶端。帳號執行緒執行網路迴圈、訂閱和回呼，避免訂閱確認早於訊息編號的登記。連線與雲端 API 都驗證 TLS。正式入口不列舉帳號下的設備。

- 每台設備用一個 SUBSCRIBE 訂閱固定的 property 與讀取回覆。依訊息編號配對 SUBACK，兩項均成功才允許補讀。依完整主題分派上報，再由解碼器排除設備序號不符的報頭。初次訂閱的提早上報保留實際接收時間。訂閱重試或同 SN 在退訂確認前重新加入時，要等新的 SUBACK 才接收上報。
- 單台訂閱被拒時清空該台的讀數，保留拒絕項目與返回碼。普通重連沿用同一批憑據時仍遵守該台的認證冷卻。訂閱入隊失敗或 30 秒內沒有確認時單獨退避重訂。其他設備可以繼續接收訊息及補讀。設備沉默、讀數過期或無法解碼不觸發帳號重連。
- 帳號連線中斷時，所有所屬設備清空即時值並中止 AC 配對，保留各自的事件歷史、解碼器及補讀冷卻。網路重試沿用登入與憑據，等待時間指數增加，加入抖動後仍在上下限內。至少有一項設備訂閱持續正常 60 秒才重設退避。
- 連線認證被拒（134、135），或所有在用設備都明確被拒訂閱時，按上次領證時間限制刷新頻率。只有個別設備被拒時不換證。憑據年齡達到 `ECOFLOW_MQTT_CREDENTIAL_TTL_SECONDS` 時，在下一次建連前換證。預設 86400 秒是本機復用策略，設為 0 停用年齡檢查。健康連線不因計時到期而中斷。換證先用已有 Token。領證回 HTTP 401、403 或 API 明確拒絕時，清除登入並等候重試。429 保留 Token 並按認證冷卻等待。
- 帳號級事件按當時在池的設備記錄，晚加入者不追溯先前嘗試。一次 MQTT 嘗試共用一份 `SessionResult`，重複的斷線回呼不再計數。實際嘗試重連時同時更新重連總數及按原因分組的計數。期間 API 失敗不覆寫待重連原因。單台重新訂閱不增加重連計數。

## 快照、時間與就緒

[欄位選擇](../../ecoflow_exporter/metrics.py) 逐項驗證候選來源，選擇本機接收時間最新的有效值。Exporter 以 Unix 時間記錄接收時刻，Mac 工具以單調時鐘計算欄位年齡。報頭中的設備時間不參與新鮮度判斷。

| 情況 | 判斷 |
|---|---|
| 欄位年齡正好 120 秒 | 預設仍有效，超過 120 秒才過期。時間戳晚於目前時間的來源不可用 |
| 只有功率或累計電量更新 | 只更新對應欄位及最近即時訊息時間。SOC 與 AC 旗標的接收時間保持不變 |
| MQTT 已訂閱但無相容解碼器 | 顯示 `unsupported_model` 或 `model_conflict`，省略物理讀數，`probe_success=0` |
| 有相容解碼器，但尚無任何即時欄位 | 先為 `waiting_data`，訂閱後超過新鮮度門檻則為 `no_data` |
| 已有欄位，核心讀數仍不完整 | 任一核心欄位選出的有效值已過期時為 `stale_data`，其餘缺值或無效時為 `incomplete_data` |
| 已連線、已訂閱，SOC 與 AC 旗標都有效且新鮮 | 狀態為 `ready`，`probe_success=1`。0% 與 AC 旗標 0 都是有效值 |

缺值、過期或失聯時，省略對應物理數值並輸出可用性。仍有有效來源及接收時間時，可以查看過期欄位的年齡。斷線後舊欄位已清空。只要任一物理量可用，`ecoflow_telemetry_available` 就可為 1，核心讀數仍須另外檢查。

最近成功時間取兩項核心讀數中較新的接收時刻。有效核心更新後兩項都新鮮，或 SUBACK 確認先前收到的兩項仍新鮮時，才記錄成功並清零連續失敗次數。最近失敗原因和時間仍保留。快取、補讀回覆、單獨的型號資訊和 HTTP 抓取均不推進成功時間。缺值或過期無法證明設備已離線，詳見[採集診斷](../troubleshooting.zh-TW.md)。

## AC 事件與配對

`Collector.receive` 在更新即時欄位的同一把鎖內呼叫 `_ACEvents.observe`。只看 `plug_in_info_ac_charger_flag`。AC 輸入為 0 W 或 0 V、輸出功率變動與 MQTT 失聯均不代表市電中斷。

1. 第一個有效旗標只建立基準。連續收到相同旗標會延續觀察，不增加計數。缺少旗標的增量封包不刷新基準。
2. 相鄰兩次有效旗標的本機時間差和單調時鐘差都必須在 `[0, stale_seconds]` 內。任一時鐘倒退或間距超限時，當前值改作新基準。無效旗標、未訂閱、斷線或型號衝突會中止配對，下一個有效值重新建立基準。
3. 連續的 `1 → 0` 累加中斷次數、記錄本機時間、保存單調時鐘起點並清除上次時長。`0 → 1` 累加恢復次數並記錄本機時間。只有本次中斷起點仍有效時才計算時長。若首次看到 0，之後連續收到 1，可計恢復一次，沒有可配對的中斷時長。

例如在第 0 與 15 秒抓取，兩次都可能看到 1。若第 3 秒收到 0、第 10 秒收到 1，第二次抓取會同時讀到兩個計數各增加 1 和 7 秒的時長。對照[事件回放](../../tests/test_ac_events.py)和[實際容器測試](validation.md#兩次抓取間的-7-秒中斷)。

同一設備會話內重連會保留既有事件歷史，回收會話或進程重啟後重新累計。雲端未送達的變化無法補建。事件若在下一次抓取前隨會話消失，採集端也無法讀到。[告警規則](../../examples/ALERTS.md)與[儀表板](../../examples/GRAFANA.md)獨立運作，exporter 無須監控系統的管理權限。

## 傳輸與實測邊界

自 v0.2.0 起，HTTP 與 HTTPS 共用預設埠 9098，由 `EXPORTER_TLS_ENABLED` 明確選擇。宿主機綁定位址、來源存取限制與協議選擇彼此獨立。服務不根據來源地址切換協議。[自簽工具](../../scripts/generate_tls.py) 可由映像的 `--generate-tls` 單次產生伺服器憑證與私鑰，正式服務唯讀掛載。採集端的信任設定及 EcoFlow 雲端 HTTPS／MQTT TLS 驗證獨立於 exporter 的 TLS 開關。實際操作見[部署](../deployment.zh-TW.md)、[設定](../configuration.zh-TW.md)與[遷移](../migration.zh-TW.md)。

- 中國區 R651 與 R655 已有實機記錄。R654 沿用相同 schema，仍待實測。詳見[支援的設備](../devices.zh-TW.md)。
- 早期中國區實測中官方 `iot-open` API 回覆服務不可用，因此目前使用 App 帳密登入及 App MQTT certification，未使用官方 AK/SK。RIVER 3 UPS 的官方手冊未列出 Plus 的 USB-B／Power Manager 通訊路徑，因此未採用 Plus 的 USB/NUT 方案。部署檔未使用 privileged、host network、USB 或藍牙。
- 早期版本曾在臨時 Debian VM 驗證 Linux ARM64 與 QEMU 模擬的 AMD64 容器。這些測試未部署至使用者的 VM 或 CT，也未驗收實際市電中斷與恢復。各版證據分列於[驗證記錄](validation.md)。

[協議與補讀](protocol.md) · [原始碼索引](source-map.md) · [測試指南](testing.md) · [開發待辦](roadmap.md)
