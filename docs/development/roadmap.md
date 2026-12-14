# EcoFlow Exporter 待辦清單

已完成項目保留對應測試及[驗證記錄](validation.md)。未完成項目列出尚缺的證據與候選工作，版本標題表示提出或實作時的背景。

## v0.5.0 · 自動識別設備型號

- [x] **MODEL-01　按設備選擇解碼器。** [型號表](../../device_models.py) 與 [共用協議](../../protocol.py) 比對 SN 前綴及即時產品 ID。未知、僅識別和衝突設備不解碼即時讀數或發送補讀請求。見 [合成協議與會話測試](../../test_device_models.py)。
- [x] **MODEL-02　顯示識別依據。** `/probe` 增加 `ecoflow_device_info`，同步 [Grafana 範例](../../examples/GRAFANA.md) 和 [Mac 摘要](../../probe/ecoflow-wifi-cloud-probe/README.md)。見 [指標測試](../../test_metrics.py) 與 [驗證記錄](validation.md)。
- [ ] **MODEL-03　實機確認產品 ID 與新機型。** [中國區單台 R655 實測](validation.md) 的 98 個即時顯示報頭均帶有產品 ID 17665，未收到運行報頭。仍需核對其他設備及固件、運行報頭、R654 的協議相容性與其他機型的原生欄位及讀取方式。

## v0.4.0 · AC 輸出累計電量

- [x] **DATA-03　讀取設備原生 AC 輸出累計電量。** [共用協議](../../protocol.py) 解析顯示統計項 2，由 `/probe` 輸出 `ecoflow_ac_output_energy_wh`，Mac 摘要同步顯示。見 [協議測試](../../test_protocol.py)、[指標測試](../../test_metrics.py) 與 [驗證記錄](validation.md)。
- [ ] **DATA-04　確認累計起點與重置條件。** [兩台 R655 的短期觀察](validation.md) 支持 1 Wh 的換算，尚未驗證跨日、設備重啟或計數溢出時的行為。AC 輸入、光伏與電池充放電累計量仍缺少可驗證的讀數。

## v0.3.0 · 採集狀態與故障診斷

v0.3.0 以 v0.2.0（`89b7903`）為基線，範圍為採集診斷、運行資訊、重構與刪減。實機驗證和 MQTT 優化另列。測試範圍見 [驗證記錄](validation.md)。

- [x] **OBS-02　區分失敗階段。** [採集器](../../collector.py) 分開記錄登入、取得 MQTT 憑據、連線與訂閱失敗。以固定的訂閱項目和數字返回碼定位拒絕，不暴露 topic。[診斷測試](../../test_diagnostics.py) 涵蓋連線與訂閱拒絕、逾時、斷線及敏感資料遮蔽。
- [x] **OBS-03　提供採集診斷指標。** [指標](../../metrics.py) 區分等候上報、長時間無資料、核心欄位不完整、過期和就緒。最近成功時間取自有效核心欄位接收時刻，保留最近失敗資訊、連續失敗次數和按原因統計的重連嘗試。見 [測試](../../test_diagnostics.py) 與 [說明](../troubleshooting.zh-TW.md)。
- [x] **OBS-04　提供運行資訊。** [版本資訊](../../build_info.py) 由 `/metrics` 輸出，含版本、提交與 Python 版本。[容器檢查](../../.github/scripts/smoke-container.sh) 覆蓋建置時提交和未提供提交兩種情況。

## P0 · 隱私與漏報

- [x] **SEC-01　將帳號和密碼移出抓取 URL 與標籤。** [Basic Auth](../../vmagent.yml) 支援明文和憑據檔，同帳號多台設備共用 job。`sn` 保留為普通標籤，並作為抓取參數。Exporter 不持久化帳密，使用者自行選擇 HTTP 或 HTTPS，無來源網段判斷。舊 URL 帳密預設關閉，混用時拒絕。詳見 [遷移說明](../migration.zh-TW.md)、[傳輸測試](../../test_transport.py) 和 [驗證記錄](validation.md)。
- [x] **DATA-01　修復 CMS 心跳電量解碼。** v0.1.1 的兩個入口皆解析 `msg32_2_1.cms_batt_soc`，保留 0% 與小數。缺值不刷新時間，同一包內的異常值不覆蓋有效值。見 [協議測試](../../test_protocol.py) 和 [Mac 測試](../../probe/ecoflow-wifi-cloud-probe/test_probe.py)。
- [x] **AC-01　保存兩次抓取之間的 AC 狀態變化。** v0.2.0 在 [Collector.receive](../../collector.py) 記錄斷開與恢復次數、最近時間和完整時長。見 [假時鐘測試](../../test_ac_events.py) 與 [容器中的 7 秒中斷回放](validation.md)。
- [ ] **AC-02　實機對照。** 在有實機測試條件時，對照市電、設備原生旗標、接收時間與實際通知送達時間，確認上報延遲及監控網路失聯時的行為。

## P1 · 採集可靠性與驗證

- [x] **TLS-01　支援自簽 HTTPS 直連。** [自簽工具](../../scripts/generate_tls.py) 產生含 SAN 的伺服器憑證，拒絕覆寫。採集端信任公開憑證，私鑰留在 exporter 主機。見 [部署與換證](../deployment.zh-TW.md)、[傳輸測試](../../test_transport.py) 和 [驗證記錄](validation.md)。

- [x] **DATA-02　統一有效性、補讀和就緒判斷。** v0.1.1 兩端共用 [有效性與補讀規則](../../recovery.py)。[快照測試](../../test_exporter.py) 和 [Mac 補讀測試](../../probe/ecoflow-wifi-cloud-probe/test_read_recovery.py) 覆蓋合法零值、備選來源、無效值冷卻、斷線、時間回撥和 120 秒邊界。
- [x] **POOL-01　滿載時保護活躍會話。** v0.1.1 在容量 2、3 台輪流抓取 5 輪的 [模擬](../../test_pool.py) 中只建立 2 次、主動驅逐 0 次、拒絕 5 次。超額目標回 503，閒置達 TTL 後可回收名額。
- [x] **POOL-02　修正建立失敗與停機時序。** v0.1.1 啟動失敗可清理後重試，停止時拒絕新會話並通知所有採集執行緒，共用等待期限。見 [併發與停機測試](../../test_pool.py)。
- [x] **TEST-01　修正 [Mac 實機驗證](../../validation/live_smoke.py)。** v0.1.1 使用 macOS 根證書及分類錯誤，逐次解析 HTTP 回應並檢查憑據遮蔽。見 [離線測試](../../test_live_smoke.py) 和 [實測結果](validation.md)。先前登入失敗的根因未確定。
- [ ] **TEST-02　確認手機 App 完全退出時的長期運行。** 在已確認手機狀態的條件下重跑 [實機驗證](testing.md)，記錄啟動時間與超過 120 秒後的補讀、恢復。另以 Linux 容器執行相同設備的驗證。
- [x] **CI-01　補齊 [發布檢查](../../.github/workflows/publish-container.yml)。** PR 和 push 先跑離線測試、密鑰掃描、規則測試和[容器檢查](../../.github/scripts/smoke-container.sh)。發布前驗證兩個架構的映像，只有 main 產生 `latest`。見 [本機驗證和標籤模擬](validation.md)。v0.2.0 的 [main](https://github.com/sqkkyzx/ecoflow-exporter/actions/runs/49226136013) 和 [版本](https://github.com/sqkkyzx/ecoflow-exporter/actions/runs/49226518242) 工作流程均通過。
- [x] **OBS-01　交付可選的 [vmalert 規則](../../examples/ALERTS.md) 和 [Grafana 儀表板](../../examples/GRAFANA.md)。** 已以[合成序列](../../examples/vmalert.test.yml)驗證告警觸發和恢復，儀表板已在隔離環境匯入。詳見 [驗證記錄](validation.md)。

## P2 · 重構與刪減

- [x] **REF-01　分離服務與設備設定。** [設定模組](../../config.py) 共用校驗，`Config.from_probe()` 直接接受請求參數與服務設定。雲端、採集、會話池和 HTTP 已拆分，見 [檔案索引](source-map.md)、[設定測試](../../test_config.py) 和 [傳輸測試](../../test_transport.py)。
- [x] **REF-02　共用協議解碼。** Mac 入口經 [shared.py](../../probe/ecoflow-wifi-cloud-probe/shared.py) 使用根目錄 [protocol.py](../../protocol.py)、[recovery.py](../../recovery.py) 與唯一一份 [vendor](../../vendor/)。[協議測試](../../test_protocol.py) 和 [Mac 入口測試](../../probe/ecoflow-wifi-cloud-probe/test_probe.py) 均通過，保留原件、授權與來源聲明。
- [x] **DEL-01　移除舊介面。** [HTTP 服務](../../web.py) 只使用正式會話池，刪除直接傳入單一 Collector 的分支與 `render_metrics` 的未使用參數。[HTTP 測試](../../test_exporter.py) 涵蓋登入失敗、斷雲、恢復、不同設備就緒與服務停止。

## 後續評估 · 不納入 v0.3.0

- [ ] **MQTT-01　評估憑據更新與重連策略。** 先利用新診斷區分 App 登入、領取 MQTT 憑據與訂閱被拒的問題，再評估過期刷新與重試方式。
- [ ] **POOL-03　評估同帳號多設備共用登入與 MQTT。** 先確認訂閱權限、憑據刷新和設備隔離。以兩台設備驗證個別離線、移除及更新憑據不影響其他設備，再決定是否替代現行每設備一條會話的設計。
