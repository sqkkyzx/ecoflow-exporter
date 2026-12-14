# 測試與證據索引

## Mac 採集工具

位於 `probe/ecoflow-wifi-cloud-probe/`。依賴安裝方式見 [開發指南](../AGENTS.md)。在專案根目錄分開執行兩組測試。

- `probe.py`：中國區 App login、MQTT certification、RIVER 3 protobuf 解碼和按需 GET。
- `credential_store.py`：macOS Keychain 密碼保存。
- `profile_store.py`：手機號／SN 本機設定保存。
- `console_view.py`：繁體中文摘要。
- `shared.py` 從根目錄的 `protocol.py` 和 `recovery.py` 匯入共用的解碼、唯讀 GET、有效性與補讀規則。保留完整專案目錄，包括根目錄的 `vendor/`。
- `test_*.py`：解碼、Keychain mock、profile、摘要、新鮮度和 recovery 測試。
- 專案根目錄下的 `.agents/probe/results/` 保存歷次採集 JSONL。

執行：

```sh
python -m unittest discover -s probe/ecoflow-wifi-cloud-probe -p 'test_*.py' -v
```

## Exporter 自動化測試

| 檔案 | 主要覆蓋 |
|---|---|
| [test_config.py](../test_config.py) | 服務設定和設備參數分離、區域、別名、密碼空白與錯誤遮蔽 |
| [test_diagnostics.py](../test_diagnostics.py) | 登入、憑據取得、MQTT 連線、訂閱拒絕、提早上報、資料新鮮度、失敗次數與版本資訊 |
| [test_protocol.py](../test_protocol.py) | CMS 巢狀電量、AC 輸出累計電量統計項、明確的零、混合封包衝突、缺值不刷新 |
| [test_exporter.py](../test_exporter.py) | 設定與遮蔽、TLS 與授權錯誤、HTTP、重連、補讀、120 秒邊界與單次快照 |
| [test_ac_events.py](../test_ac_events.py) | 7 秒中斷、去重、首次讀數、快取、過期、斷線、時鐘回撥、跨設備隔離與 TTL 回收 |
| [test_metrics.py](../test_metrics.py) | 有效來源、可用性、數值省略、單位和標籤 |
| [test_pool.py](../test_pool.py) | 滿載保護、503、回收、建立失敗回滾、併發停止與共用期限 |
| [test_transport.py](../test_transport.py) | HTTP 來源地址無關、自簽憑證產生與禁止覆寫、DNS／IP SAN、信任驗證、健康檢查、異常遮蔽 |
| [test_live_smoke.py](../test_live_smoke.py) | 合成 HTTP 回應、根證書、洩漏攔截、過期補讀與恢復驗收 |

```sh
python -B -m unittest discover -s . -p 'test_*.py' -v
```

## AC 事件與可選範例

[回放測試](../test_ac_events.py) 在 0 秒與 15 秒抓取，分別於 3 秒和 10 秒送入斷開與恢復。即使兩次 AC 讀數都為 1，兩個計數器各應新增 1，最近中斷時長為 7 秒。再以 [規則測試](../examples/vmalert.test.yml) 驗證觸發與解除。請在 `examples/` 內執行 `promtool check rules vmalert.yml` 和 `promtool test rules vmalert.test.yml`。其他驗證見 [告警說明](../examples/ALERTS.md) 和 [儀表板說明](../examples/GRAFANA.md)。

## Basic Auth 與傳輸驗證

使用合成設備。`test_transport.py` 會在臨時目錄執行[自簽工具](../scripts/generate_tls.py)，未安裝 `openssl` 時會跳過相關測試。兩種 Compose 設定都要檢查。

```sh
docker compose config --quiet
EXPORTER_TLS_ENABLED=true docker compose config --quiet
docker compose -f compose.yaml -f compose.https.yaml config --quiet
promtool check config --syntax-only vmagent.yml
```

在 Linux Docker 主機上，從專案根目錄執行以下本機映像檢查。將架構換成實際平台。腳本會在臨時目錄產生自簽憑證並測試 HTTP、HTTPS、唯讀掛載、健康檢查與正常停止，全程無須設備帳密。

```sh
docker build -t ecoflow-exporter:local .
bash .github/scripts/smoke-container.sh ecoflow-exporter:local linux/arm64
```

確認 `/metrics` 的 `ecoflow_exporter_build_info` 和建置來源一致。CI 以 `VCS_REF` 傳入完整提交 SHA，容器檢查會與 `GITHUB_SHA` 比對。原始碼啟動和預設本機建置的 `revision` 為 `unknown`。未提供設備憑據的 `/metrics` 不應建立會話或輸出設備診斷。

依 [HTTPS 直連步驟](../README.md) 在臨時目錄執行 `--generate-tls`。同一對檔案下切換 `EXPORTER_TLS_ENABLED`，確認服務與健康檢查同時切換。開啟 TLS 時缺少私鑰必須停止啟動。以合成資料分開驗證採集端原生支援的三種連線方式。嚴格驗證時，錯誤名稱和另一張同名自簽憑證都應在握手階段失敗。確認健康檢查拒絕缺少 SAN 的憑證。

以真實採集程式做離線整合時，只在回環網路執行。替換樣例中的目標地址，分別測試 YAML 明文與檔案兩種認證資料來源，停用對外寫入，將 MQTT 端替換為合成 collector。同一 job 配置兩台設備，檢查 `/api/v1/targets` 的抓取狀態、URL 和最終樣本。確認每台設備的 `sn`、別名與讀數一致，沒有 `exported_sn`，URL、樣本和日誌不含帳密或完整 Basic 編碼。另檢查配置頁是否顯示使用者名稱，確認明文密碼有遮蔽，並測試不匹配的憑證會被拒絕。實際代理、VPN 通道及來源存取規則需要在各自部署環境驗證。

## 真實設備端到端測試

只在有實機測試需求時執行。先用 Mac 啟動器建立本機 profile 和鑰匙圈項目，確認 `127.0.0.1:9098` 可用。針對手機 App 退出的測試，先完全退出 App，並記錄測試期間有無開啟設備頁。腳本無法自行判定手機狀態。

```sh
python -B validation/live_smoke.py
python -B validation/live_smoke.py --check-recovery
```

兩個命令是獨立測試，各建立一個短期會話。將帳號和本機鑰匙圈密碼放入回環 HTTP 的 Basic 標頭，URL 帶 SN 和別名並停用重定向。從每次 `/probe` 回應驗證 `probe_success`、SOC、AC、欄位年齡、可用性和計數，不額外呼叫會話池。此腳本直接抓取 exporter，未經採集端附加 `sn` 標籤。寫檔前檢查有無帳密或完整 SN。摘要和最後一次抓取的指標保留在 `.agents/validation/` 下。

- 一般測試每 10 秒抓取本機 HTTP 一次，約 150 秒。結束時要求已登入、取得即時資料、電量與 AC 旗標有效且只登入一次。輸出至 `live/`。
- `--check-recovery` 每秒抓取本機 HTTP，最多 6 分鐘，雲端仍僅按需補讀。先觀察到就緒，再觀察到核心欄位超過 120 秒、過期補讀計數增加且未全部入隊失敗、重新就緒，才記錄 `recovery_observed=true` 並結束。輸出至 `recovery/`。若設備持續上報而未過期，這項測試沒有足夠證據，會以非零碼結束。觀測到恢復不能單獨證明是 GET 引起。

腳本優先使用顯式設定的 `SSL_CERT_FILE`。macOS 未指定時，復用或從系統根證書匯出 `.agents/certs/mac-system-roots.pem`。全程驗證 TLS。排查時留意 `tls_certificate`、`tls`、`dns`、`timeout` 和 `network`，另查 HTTP 狀態碼、`api_rejected` 和 MQTT 拒絕碼。歷次結果見 [驗證記錄](../VALIDATION.md)。
