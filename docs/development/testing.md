# 測試與證據索引

執行命令前請回到倉庫根目錄。先按改動範圍選擇離線測試，涉及共用協議、型號或補讀時要跑兩組。各版本實際完成的項目與限制見[驗證記錄](validation.md)。

## 建立環境與執行離線測試

新環境可用與容器相同的 Python 3.12。安裝依賴後，測試使用合成資料與 mock，無須真實帳號、外部 MQTT 或鑰匙圈。Exporter 測試集中在 [tests/](../../tests/)，原來的 `discover -s .` 也能找到這組測試。Mac 工具測試要另外執行。

```sh
python3 -m venv .agents/work/dev
.agents/work/dev/bin/python -m pip install -r requirements.txt -r probe/ecoflow-wifi-cloud-probe/requirements.txt
.agents/work/dev/bin/python -B -m unittest discover -s tests -p 'test_*.py' -v
.agents/work/dev/bin/python -B -m unittest discover -s probe/ecoflow-wifi-cloud-probe -p 'test_*.py' -v
```

## Exporter 自動化測試

| 檔案 | 主要覆蓋 |
|---|---|
| [test_config.py](../../tests/test_config.py) | 服務設定和設備參數分離、區域、別名、密碼空白與錯誤遮蔽 |
| [test_diagnostics.py](../../tests/test_diagnostics.py) | 登入、憑據取得、MQTT 連線、訂閱拒絕、提早上報、資料新鮮度、失敗次數與版本資訊 |
| [test_device_models.py](../../tests/test_device_models.py) | 前綴與產品 ID、跨設備報頭、快取排除、衝突清值、重連與回收、無相容解碼器時停用補讀 |
| [test_protocol.py](../../tests/test_protocol.py) | CMS 巢狀電量、AC 輸出累計電量統計項、明確的零、混合封包衝突、缺值不刷新 |
| [test_extra_readings.py](../../tests/test_extra_readings.py) | BMS、顯示與運行報文的選用欄位，涵蓋單位換算、不同命令的同名欄位、快取、過期和補讀隔離 |
| [test_exporter.py](../../tests/test_exporter.py) | 設定與遮蔽、TLS 與授權錯誤、HTTP、重連、補讀、120 秒邊界與單次快照 |
| [test_ac_events.py](../../tests/test_ac_events.py) | 7 秒中斷、去重、首次讀數、快取、過期、斷線、時鐘回撥、跨設備隔離與 TTL 回收 |
| [test_metrics.py](../../tests/test_metrics.py) | 有效來源、可用性、數值省略、單位和標籤 |
| [test_account_pool.py](../../tests/test_account_pool.py) | 多設備同時首次抓取、登入共用、密碼和區域隔離、啟動失敗、閒置回收與停機 |
| [test_account_recovery.py](../../tests/test_account_recovery.py) | 假時鐘、訂閱重試、延遲回呼、補讀隔離、憑據時效、API 限流與退避 |
| [test_shared_broker.py](../../tests/test_shared_broker.py) | 回環 TLS、Paho 與 MQTT 3.1.1、動態加入和移除、拒絕、斷線換證及重新訂閱 |
| [test_pool.py](../../tests/test_pool.py) | 滿載保護、503、回收、建立失敗回滾、併發停止與共用期限 |
| [test_transport.py](../../tests/test_transport.py) | HTTP 來源地址無關、自簽憑證產生與禁止覆寫、DNS／IP SAN、信任驗證、健康檢查、異常遮蔽 |
| [test_live_smoke.py](../../tests/test_live_smoke.py) | 合成 HTTP 回應、根證書、洩漏攔截、過期補讀與恢復驗收 |

### 型號與協議回歸

在 [協議](protocol.md) 的各層使用合成 Protobuf。單獨解析欄位時可測 `decode_message`，判斷設備型號時改用 `DeviceDecoder`。會話層透過 `Collector.receive` 或 `SessionPool.snapshot` 確認下列行為。

- 分別測試支援、試用、僅識別及未知前綴。對照同包衝突、跨設備報頭、retained、讀取回覆和 MQTT 重連。衝突後立即移除物理量，不新增 AC 事件，不發 GET。會話回收後可重新判斷。
- 在同包混合空統計項、類型 2 無內容、明確的 0、重複讀數及其他類型。確認只有有效的 AC 輸出項可更新累計電量，最後一筆有效值即使較小也要保留。不要用功率或其他端口的電量補值。
- 用假時鐘比較 120 秒邊界與剛過期的結果。只有功率或累計電量更新時，原有 SOC、AC 旗標及最近成功時間不得前進。累計電量即使過期也不觸發 GET。
- 在相同目標併發首次抓取、同目標不同別名與不同設備三種情況下，分別檢查會話數、設備標籤和讀數隔離。確認 `/metrics` 不會建立會話，也不包含 `ecoflow_device_info`。

## Mac 採集工具

[Mac 工具](../../probe/ecoflow-wifi-cloud-probe/README.md) 位於 `probe/ecoflow-wifi-cloud-probe/`。保留完整專案目錄，包括 [ecoflow_exporter/](../../ecoflow_exporter/) 與 [vendor/](../../vendor/)。若要確認獨立執行，在另一個乾淨環境只安裝該工具的 [requirements.txt](../../probe/ecoflow-wifi-cloud-probe/requirements.txt)，執行上方第二組測試。該環境無須 Prometheus 套件。

| 模組 | 測試 |
|---|---|
| [probe.py](../../probe/ecoflow-wifi-cloud-probe/probe.py) 處理中國區 App 登入、MQTT 憑據、RIVER 3 Protobuf 解碼與按需 GET | [解碼、型號與快取](../../probe/ecoflow-wifi-cloud-probe/test_probe.py) |
| [shared.py](../../probe/ecoflow-wifi-cloud-probe/shared.py) 從 `ecoflow_exporter` 匯入協議、型號、唯讀 GET、有效性與補讀規則 | [讀取冷卻與欄位新鮮度](../../probe/ecoflow-wifi-cloud-probe/test_read_recovery.py) |
| [credential_store.py](../../probe/ecoflow-wifi-cloud-probe/credential_store.py) 管理 macOS 鑰匙圈密碼 | [Keychain mock](../../probe/ecoflow-wifi-cloud-probe/test_credential_store.py) |
| [profile_store.py](../../probe/ecoflow-wifi-cloud-probe/profile_store.py) 保存手機號與 SN 等本機設定 | [設定檔讀寫](../../probe/ecoflow-wifi-cloud-probe/test_profile_store.py) |
| [console_view.py](../../probe/ecoflow-wifi-cloud-probe/console_view.py) 顯示繁體中文摘要 | [摘要、缺值與舊記錄回放](../../probe/ecoflow-wifi-cloud-probe/test_console_view.py) |

歷次採集 JSONL 在根目錄的 `.agents/probe/results/`。日常回歸使用合成資料，不依賴這些本機檔案。

## AC 事件與可選範例

[回放測試](../../tests/test_ac_events.py) 在 0 秒與 15 秒抓取，分別於 3 秒和 10 秒送入斷開與恢復。即使兩次 AC 讀數都為 1，兩個計數器各應新增 1，最近中斷時長為 7 秒。部署和判讀方式見[告警說明](../../examples/ALERTS.md)與[儀表板說明](../../examples/GRAFANA.md)。

從倉庫根目錄執行。測試使用[合成序列](../../examples/vmalert.test.yml)，無須帳號、設備或通知服務。修改規則中的別名或門檻時，要同步更新測試。

```sh
cd examples
promtool check rules vmalert.yml
promtool test rules vmalert.test.yml
vmalert -dryRun -rule=vmalert.yml
vmalert-tool unittest -disableAlertgroupLabel -files=vmalert.test.yml
```

已用 promtool 3.17.0 和 VictoriaMetrics 1.158.0 驗證八條規則。VictoriaMetrics 官方壓縮包的執行檔為 `vmalert-prod` 和 `vmalert-tool-prod`，請按安裝方式替換命令名稱。`-disableAlertgroupLabel` 用於讓兩套測試共用預期標籤。測試覆蓋告警觸發、解除、計數重置、無法配對的事件、低電量分級、失聯和多設備目標消失。實際供電與通知送達仍須另行驗證。

## Basic Auth 與傳輸驗證

使用合成設備。[test_transport.py](../../tests/test_transport.py) 會在臨時目錄執行[自簽工具](../../scripts/generate_tls.py)，未安裝 `openssl` 時會跳過相關測試。兩種 Compose 設定都要檢查。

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

依 [HTTPS 直連步驟](../deployment.zh-TW.md) 在臨時目錄執行 `--generate-tls`。同一對檔案下切換 `EXPORTER_TLS_ENABLED`，確認服務與健康檢查同時切換。開啟 TLS 時缺少私鑰必須停止啟動。以合成資料分開驗證 HTTP、嚴格驗證的 HTTPS 及採集端略過驗證的 HTTPS。最後一種只用於隔離環境的相容性測試，不能用來通過實機驗收。嚴格驗證時，錯誤名稱和另一張同名自簽憑證都應在握手階段失敗。確認健康檢查拒絕缺少 SAN 的憑證。

以真實採集程式做離線整合時，只在回環網路執行。替換樣例中的目標地址，分別測試 YAML 明文與檔案兩種認證資料來源，停用對外寫入，將 MQTT 端替換為合成 collector。同一 job 配置兩台設備，檢查 `/api/v1/targets` 的抓取狀態、URL 和最終樣本。確認每台設備的 `sn`、別名與讀數一致，沒有 `exported_sn`，URL、樣本和日誌不含帳密或完整 Basic 編碼。另檢查配置頁是否顯示使用者名稱，確認明文密碼有遮蔽，並測試不匹配的憑證會被拒絕。實際代理、VPN 通道及來源存取規則需要在各自部署環境驗證。

## 真實設備端到端測試

**以下命令會使用真實憑據並連線 EcoFlow 雲端。** 只在有實機測試需求時執行。先用 Mac 啟動器建立本機 profile 和鑰匙圈項目，確認 `127.0.0.1:9098` 可用。針對手機 App 退出的測試，先完全退出 App，並記錄測試期間有無開啟設備頁。腳本無法自行判定手機狀態。

```sh
.agents/work/dev/bin/python -B validation/live_smoke.py
.agents/work/dev/bin/python -B validation/live_smoke.py --check-recovery
```

兩個命令是獨立測試，各建立一個短期會話。將帳號和本機鑰匙圈密碼放入回環 HTTP 的 Basic 標頭，URL 帶 SN 和別名並停用重定向。從每次 `/probe` 回應驗證 `probe_success`、SOC、AC、欄位年齡、可用性和計數，不額外呼叫會話池。此腳本直接抓取 exporter，未經採集端附加 `sn` 標籤。寫檔前檢查有無帳密或完整 SN。摘要和最後一次抓取的指標保留在 `.agents/validation/` 下。

- 一般測試每 10 秒抓取本機 HTTP 一次，約 150 秒。結束時要求已登入、取得即時資料、電量與 AC 旗標有效且只登入一次。輸出至 `live/`。
- `--check-recovery` 每秒抓取本機 HTTP，最多 6 分鐘，雲端仍僅按需補讀。先觀察到就緒，再觀察到核心欄位超過 120 秒、過期補讀計數增加且未全部入隊失敗、重新就緒，才記錄 `recovery_observed=true` 並結束。輸出至 `recovery/`。若設備持續上報而未過期，這項測試沒有足夠證據，會以非零碼結束。觀測到恢復不能單獨證明是 GET 引起。

腳本優先使用顯式設定的 `SSL_CERT_FILE`。macOS 未指定時，復用或從系統根證書匯出 `.agents/certs/mac-system-roots.pem`。全程驗證 TLS。排查時留意 `tls_certificate`、`tls`、`dns`、`timeout` 和 `network`，另查 HTTP 狀態碼、`api_rejected` 和 MQTT 拒絕碼。歷次結果見 [驗證記錄](validation.md)。
