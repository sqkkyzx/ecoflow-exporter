# EcoFlow Exporter 待辦清單

審閱基線為 `7765199`（2026-12-13）。優先處理憑據暴露與漏報，再處理穩定性和維護成本。已完成項目附測試，實機驗證範圍見 [驗證記錄](VALIDATION.md)。

## P0 · 隱私與漏報

- [x] **SEC-01　將帳號和密碼移出抓取 URL 與標籤。** [Basic Auth](vmagent.yml) 支援明文和憑據檔，同帳號多台設備共用 job。`sn` 保留為普通標籤，並作為抓取參數。Exporter 不持久化帳密，使用者自行選擇 HTTP 或 HTTPS，無來源網段判斷。舊 URL 帳密預設關閉，混用時拒絕。詳見 [遷移說明](README.md)、[傳輸測試](test_transport.py) 和 [驗證記錄](VALIDATION.md)。
- [x] **DATA-01　修復 CMS 心跳電量解碼。** v0.1.1 的兩個入口皆解析 `msg32_2_1.cms_batt_soc`，保留 0% 與小數。缺值不刷新時間，同一包內的異常值不覆蓋有效值。見 [協議測試](test_protocol.py) 和 [Mac 測試](probe/ecoflow-wifi-cloud-probe/test_probe.py)。
- [x] **AC-01　保存兩次抓取之間的 AC 狀態變化。** v0.2.0 在 [Collector.receive](exporter.py) 記錄斷開與恢復次數、最近時間和完整時長。見 [假時鐘測試](test_ac_events.py) 與 [容器中的 7 秒中斷回放](VALIDATION.md)。
- [ ] **AC-02　實機對照。** 在有實機測試條件時，對照市電、設備原生旗標、接收時間與實際通知送達時間，確認上報延遲及監控網路失聯時的行為。

## P1 · 採集可靠性與驗證

- [x] **TLS-01　支援自簽 HTTPS 直連。** [自簽工具](scripts/generate_tls.py) 產生含 SAN 的伺服器憑證，拒絕覆寫。採集端信任公開憑證，私鑰留在 exporter 主機。見 [部署與換證](README.md)、[傳輸測試](test_transport.py) 和 [驗證記錄](VALIDATION.md)。

- [x] **DATA-02　統一有效性、補讀和就緒判斷。** v0.1.1 兩端共用 [有效性與補讀規則](recovery.py)。[快照測試](test_exporter.py) 和 [Mac 補讀測試](probe/ecoflow-wifi-cloud-probe/test_read_recovery.py) 覆蓋合法零值、備選來源、無效值冷卻、斷線、時間回撥和 120 秒邊界。
- [x] **POOL-01　滿載時保護活躍會話。** v0.1.1 在容量 2、3 台輪流抓取 5 輪的 [模擬](test_pool.py) 中只建立 2 次、主動驅逐 0 次、拒絕 5 次。超額目標回 503，閒置達 TTL 後可回收名額。
- [x] **POOL-02　修正建立失敗與停機時序。** v0.1.1 啟動失敗可清理後重試，停止時拒絕新會話並通知所有採集執行緒，共用等待期限。見 [併發與停機測試](test_pool.py)。
- [x] **TEST-01　修正 [Mac 實機驗證](validation/live_smoke.py)。** v0.1.1 使用 macOS 根證書及分類錯誤，逐次解析 HTTP 回應並檢查憑據遮蔽。見 [離線測試](test_live_smoke.py) 和 [實測結果](VALIDATION.md)。先前登入失敗的根因未確定。
- [ ] **TEST-02　確認手機 App 完全退出時的長期運行。** 在已確認手機狀態的條件下重跑 [實機驗證](docs/TESTING.md)，記錄啟動時間與超過 120 秒後的補讀、恢復。另以 Linux 容器執行相同設備的驗證。
- [x] **CI-01　補齊 [發布檢查](.github/workflows/publish-container.yml)。** PR 和 push 先跑離線測試、密鑰掃描、規則測試和[容器檢查](.github/scripts/smoke-container.sh)。發布前驗證兩個架構的映像，只有 main 產生 `latest`。見 [本機驗證和標籤模擬](VALIDATION.md)。遠端 Actions 結果待推送後確認。
- [x] **OBS-01　交付可選的 [vmalert 規則](examples/ALERTS.md) 和 [Grafana 儀表板](examples/GRAFANA.md)。** 已以[合成序列](examples/vmalert.test.yml)驗證告警觸發和恢復，儀表板已在隔離環境匯入。詳見 [驗證記錄](VALIDATION.md)。

## P2 · 重構與刪減

- [ ] **REF-01　分離服務與設備設定。** 抽出共同校驗，移除 `Config.from_probe()` 先組裝模擬環境再解析的過程。保留密碼原始空白、區域限制和錯誤遮蔽。按職責拆分雲端、會話、HTTP，保持既有 API 和指標相容。
- [ ] **REF-02　共用協議解碼。** v0.1.1 已共用補讀規則。後續合併兩份 `filtered`、`decode_message`、`read_request`、`app_client_id` 和重複的 vendor 檔案，保留來源與授權。跑兩組測試，檢查 Mac 雙擊入口及容器內 import，再刪副本。
- [ ] **DEL-01　移除舊介面。** 將直接傳入單一 Collector 的 HTTP 測試遷移到正式會話池，覆蓋未登入、斷雲、恢復及不同設備的就緒狀態。確認呼叫方後移除舊 HTTP 分支和 `render_metrics` 未使用的 `config` 參數。

## 後續功能

- [ ] **POOL-03　評估同帳號多設備共用登入與 MQTT。** 先確認訂閱權限、憑據刷新和設備隔離。以兩台設備驗證個別離線、移除及更新憑據不影響其他設備，再決定是否替代現行每設備一條會話的設計。
