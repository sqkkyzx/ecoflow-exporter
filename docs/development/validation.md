# 驗證記錄

各節只描述當時的版本、環境與觀察範圍。測試方法見 [測試指南](testing.md)，尚待確認的項目見 [開發待辦](roadmap.md)。

## v0.8.0 · 同帳號三台設備與選用讀數 · 2026-12-30

中國區兩台 RIVER 3 UPS（A、B）及一台 RIVER 3（C）共用一個帳號。在 macOS、Python 3.12 上分兩輪啟動新的 `SessionPool`，每 5 秒依序以回環 HTTPS Basic Auth 抓取三個目標。驗證 HTTPS、MQTT TLS 的憑證與主機名稱。補讀限於指定設備的空 Protobuf GET。未變更設備設定或現有部署。

首輪 240 秒，每台抓取 49 次，檢查原有 8 項讀數及非快取 property 的命令和數值欄位。每台都出現 8 項讀數和 23 個 32/50 心跳。第二輪 360 秒，每台抓取 73 次，以發布前的正式解碼路徑逐次比對設備別名、可用性、讀數是否存在、有限數和 120 秒有效期限。兩輪皆確認三個設備會話、一次登入、一條 MQTT 連線及各自的訂閱。全部抓取均未在回應中發現帳密、Basic 編碼或完整 SN。

| 設備 | 首次就緒（首輪 / 第二輪） | 第二輪就緒抓取 | 第二輪曾見讀數種類 | 第二輪即時 / 快取或回覆訊息 | 循環次數 | 末次電池溫度 |
|---|---|---|---|---|---|---|
| A（R655） | 65 / 40 秒 | 65 / 73 | 55 | 212 / 3 | 583 | 30 °C |
| B（R655） | 120 / 100 秒 | 53 / 73 | 55 | 221 / 4 | 293 | 30 °C |
| C（R651） | 105 / 85 秒 | 56 / 73 | 58 | 229 / 4 | 1 | 29 °C |

三台的型號識別依據均為 `sn_and_product_id`。兩輪結束時均就緒，認證、解碼、補讀入隊錯誤及重連皆為 0。上表統計整段期間出現過的讀數種類，單次抓取可因缺值或過期而較少。

- 兩輪只有 C 收到 254/22 的 AC 輸出電壓和兩路 PCS 溫度。第二輪讀數約為 225.48 V、46 °C 和 32 °C。首輪的運行報文自報完整上報週期為 300 秒。A、B 在本次觀察中未見這三項，仍無法判定韌體是否支援。
- 其餘 47 項[選用讀數](../metrics.zh-TW.md)在三台皆出現。只取已核對的命令與欄位。充放電剩餘時間曾相同、帶載時 AC 輸入電壓及電流曾為 0。這些欄位暫不輸出。電池電流保留正負號，充放電容量使用 Ah。詳見[協議說明](protocol.md)。
- 這段時間收到的原生 AC 旗標均為 1。未切斷市電、切換負載或觸發故障，未確認手機 App 狀態、實際停復電、長期恢復、所有端口非零時的讀數或測量精度。這次驗證涵蓋本機 exporter 連線實機。Mac 探測工具使用離線測試。

最終名稱改用 `_ah` 和原始狀態碼，另以首輪選用欄位的數值摘要組成合成封包重放，比對名稱、值和單位。143 項 exporter 測試與 60 項 Mac 測試通過。以明確的零值檢查 58 項讀數和 `promtool check metrics`。兩種 Compose 設定及本機建置的 linux/amd64 映像 HTTP、HTTPS 測試通過。

Prometheus 3.17.0 的 promtool 與 vmagent 1.158.0 均通過設定檢查。用同位址的五個合成目標確認別名、SN 及抓取參數，包含僅有 `device_name`、僅有 `instance` 及兩者並存。38 條儀表板查詢通過語法檢查，15 條新增查詢通過 150 項合成斷言。8 條告警規則檢查與測試通過。未匯入線上 Grafana 或部署告警。

## v0.7.0 · 中國區單台 RIVER 3（R651）· 2026-12-30

在 macOS、Python 3.12 上，使用同一台設備分三輪測試。每輪由全新的 `SessionPool` 建立會話，以回環 HTTPS Basic Auth 每 5 秒抓取一次 `/probe`。本機 HTTPS、雲端 HTTPS 和 MQTT TLS 均驗證憑證與主機名稱。只訂閱指定設備，補讀限於既有的空 Protobuf GET。每次抓取均檢查指標不含帳密、Basic 編碼或完整 SN。

| 測試 | 結果 |
|---|---|
| v0.6.0 原版（`036d786`） | 120 秒內 25 次抓取均回 200。登入及訂閱成功，狀態為 `unsupported_model`，沒有發出 GET，也沒收到訊息。就緒 0 次，結束時 `/readyz` 回 503。 |
| 僅在測試程序內將 R651 對應至既有 RIVER 3 解碼器 | 155 秒內抓取 32 次。第 5 秒已有電量、AC 輸入及輸出功率與 AC 輸出累計電量。第 105 秒首次抓到原生 AC 接入旗標，此後連續 11 次就緒。4 次缺值補讀均收到 PUBACK，4 則讀取回覆均排除於即時資料之外。 |
| 加入[前綴對照](../../ecoflow_exporter/device_models.py)後直接執行原始碼 | 260 秒內 53 次抓取均回 200。第 15 秒首次抓到電量，第 60 秒首次抓到 AC 旗標，8 項設備讀數均可用。從第 60 秒起連續 41 次就緒，結束時 `/readyz` 回 200。共 159 則訊息，157 則含即時讀數，2 則快取或讀取回覆。缺值補讀 2 次，解碼、認證、補讀入隊錯誤與重連均為 0。 |

第二輪另對非快取 property 統計報頭。66 個顯示報頭（254/21）均可解析且帶有產品 ID 17665，未見運行報頭（254/22）。顯示報頭中只有 1 個帶有 `plug_in_info_ac_charger_flag`，電量亦見於 32/2 與 32/50 心跳。AC 旗標到達前的功率讀數不會使設備就緒。與 R655 共用產品 ID，子型號由 SN 前綴區分。

第三輪的型號為 `RIVER 3`，識別依據為 `sn_and_product_id`。從接收時間觀察到兩次 AC 旗標更新，均為 1，間隔約 120 秒。抓取時最長年齡為 118.04 秒，接近預設過期門檻。未觀察到過期補讀，無法據此確認過期後的實機恢復。第 10 至 260 秒的 AC 輸出累計讀數增加 10 Wh，同期以每 5 秒的 AC 輸出功率做梯形積分約為 10.45 Wh，與每單位約 1 Wh 相符。

離線回歸通過 137 項 exporter 測試及 59 項 Mac 工具測試。[Exporter 回放](../../tests/test_device_models.py)涵蓋分批上報、排除讀取回覆、有效的 AC 旗標 0 及 AC 單獨過期。[Mac 回放](../../probe/ecoflow-wifi-cloud-probe/test_probe.py)驗證同一前綴與產品 ID、0% 電量及資料完整後停止補讀。

另以相同合成資料對照 v0.6.0 與 v0.7.0 的型號表，涵蓋啟動、訂閱、零值、快取、AC 變化、過期、斷線及產品 ID 衝突。R655、R654 各 12 份快照、各 611 個指標樣本的名稱、標籤與值均未改變。R631 與未支援的 R650、R652、R653、R656、R659 輸出也未改變。v0.7.0 的 R651 輸出與 R654 一致。

三輪均未獨立確認手機 App 狀態，未切斷市電，未驗證實際停復電與通知、長期運行或其他韌體。實機使用原生 exporter，Mac 工具只做離線回放。

## v0.6.0 · 共用登入與 MQTT 連線 · 2026-12-15

### 單台 R655 雲端採集

在 macOS Python 3.13 上，以本機回環 HTTPS Basic Auth 抓取中國區一台已設定的 RIVER 3 UPS。使用正式 SessionPool，驗證本機 HTTPS、雲端 HTTPS 和 MQTT TLS 憑證及名稱。以首次抓取為起點，每 5 秒抓取一次，另用不同別名抓取同一台 3 次。全程只訂閱並按需補讀該設備。

| 項目 | 實測結果 |
|---|---|
| 抓取 | 150 秒，34 次 `/probe` 均回 HTTPS 200，指標沒有帳密、Basic 編碼或完整 SN |
| 登入、領取 MQTT 憑據、建連 | 各 1 次。第 5 秒已有兩項訂閱確認，池內 1 台設備、1 個帳號、1 條連線 |
| 核心讀數 | 第 5 秒首次見到 SOC，第 70 秒首次見到原生 AC 旗標。自此連續 17 次主抓取就緒，結束時 `/readyz` 回 200 |
| 訊息及補讀 | 共 96 則訊息，93 則含即時讀數，3 則快取或讀取回覆。缺值補讀 3 次，過期補讀 0 次 |
| 錯誤及重連 | 解碼、認證、補讀入隊錯誤和重連均為 0。測試結束後會話及執行緒已停止 |

實機只驗證單台及別名復用。未獨立確認手機 App 狀態，未觀察到核心讀數過期，未做停復電、長期運行或實機換證。兩台設備共用登入及連線、故障隔離、重連和換證由下列回環測試驗證。

### 本機回環與故障回放

在 macOS Python 3.13 使用正式 SessionPool、Paho 2.1.0 和本機 MQTT 3.1.1 測試伺服器，驗證臨時自簽 TLS 憑證的信任與名稱。App 登入及領取 MQTT 憑據用模擬 API，設備資料均為合成資料。

| 測試 | 結果 |
|---|---|
| [動態加入及移除](../../tests/test_shared_broker.py) | 同帳號兩台設備共用 1 次登入、1 次領證和 1 條連線。各自訂閱兩個主題並發送空 Protobuf GET。第二台的 0% 和 AC 旗標 0 均有效。回收一台時退訂其主題，最後一台離開後關閉連線。 |
| [部分訂閱被拒](../../tests/test_shared_broker.py) | 第二台重新加入後，讀取回覆被拒，只有該台顯示 `subscription_rejected` 和 `get_reply=128`，沒有物理讀數。第一台繼續更新並保持就緒。 |
| [斷線及換證](../../tests/test_shared_broker.py) | 斷線後兩台都清空讀數。第一次重連沿用原憑據，測試伺服器拒絕 CONNECT，Paho 回報 135。第二次重連使用新憑據，兩台都重新訂閱並恢復就緒。共 1 次登入、2 次領證，2 次重連依原因各計 1 次。歷史 AC 中斷保留，未跨斷線計入復電。 |
| [併發與隔離](../../tests/test_account_pool.py) | 12 個同時請求、3 個 SN 只啟動 1 次登入，遲加入者不追溯先前嘗試。不同帳號、密碼及主機各自建連。測試涵蓋滿載、啟動失敗回滾、登入中回收及停機。 |
| [假時鐘及錯誤注入](../../tests/test_account_recovery.py) | 驗證訂閱逾時、亂序回覆、退訂期間重加、單台拒絕冷卻、缺少 PUBACK、補讀入隊錯誤、憑據時效與停用、領證時的 401 及 429、重連上限及 60 秒穩定門檻。 |

### 相容性與封裝

- 136 項 exporter 和 58 項 Mac 工具離線測試通過。另將帳號併發、故障回放和回環 TLS 共 19 項測試連續執行 3 輪，均通過。
- 與 v0.5.0（`3afb01b`）比較 R655、R654 的啟動、上報、合法零值、快取、AC 事件、過期和斷線。16 份合成快照中，782 個 `/probe` 樣本的名稱、標籤與值一致。登入及連線計數在共用情境的判讀見[遷移說明](../migration.zh-TW.md)。
- 核對 Dockerfile 及忽略清單，依白名單複製執行檔案後用原生 Python 啟動 HTTP 及 HTTPS。健康檢查通過，空池三項會話及連線計數均為 0，`/readyz` 回 503，缺乏授權的 `/probe` 回 401。錯誤名稱和未信任的憑證均遭拒，兩次 SIGTERM 均正常退出。
- Compose 2.39.4 通過基礎檔、TLS 開關及 HTTPS 覆蓋檔校驗。promtool 3.17.0 檢查池指標、vmagent 設定語法、8 條告警規則及規則測試。

整理目錄後，從倉庫根目錄與 `tests/` 啟動測試探索均執行 136 項，Mac 獨立環境執行 58 項。另以白名單中的 21 個檔案重跑原生 HTTP 和 HTTPS，核對預設版本資訊與指定提交識別碼。本機未建置 Linux 容器，雙架構的檢查由[發布流程](../../.github/workflows/publish-container.yml)執行。

## v0.5.0 · 型號識別與解碼器選擇 · 2026-12-14

### 中國區單台 R655 實機驗證

macOS Python 3.13 執行 `0.5.0-dev`，使用正式 SessionPool 和單台設備會話。透過本機回環 HTTPS Basic Auth 每 5 秒抓取一次 `/probe`，驗證本機 HTTPS、雲端 HTTPS 和 MQTT TLS 的憑證及名稱。只對指定設備訂閱和按需補讀，另在接收端統計報頭，不保存原始封包。以下時間從首次抓取開始算，以第一次觀察到該狀態的抓取為準。

| 項目 | 實測結果 |
|---|---|
| 觀察時間、抓取次數 | 300 秒，61 次 HTTPS 200，每次恰好一筆 `ecoflow_device_info` |
| 型號與依據 | 首次抓取依 SN 前綴顯示 RIVER 3 UPS，第 5 秒已訂閱並轉為 `sn_and_product_id`，之後未再變化 |
| 首次讀數 | 第 10 秒有電量和 AC 輸出功率，第 30 秒有 AC 輸出累計電量，第 55 秒有原生 AC 接入旗標 |
| 就緒 | 第 55 秒起連續 50 次 `probe_success=1`，結束時 `/readyz` 回 200 |
| 登入、取得 MQTT 憑據、建立連線 | 各 1 次，未重連 |
| MQTT 訊息 | 158 則，其中 156 則即時 property、2 則讀取回覆 |
| 補讀與錯誤 | 缺值補讀 2 次，過期補讀 0 次。解碼、授權、補讀入隊錯誤均為 0 |

156 個即時 Protobuf 報頭中，98 個為顯示報頭（254/21），全部帶有明確的 `product_id=17665` 且通過解碼。未收到運行報頭（254/22）。其餘 58 個報頭帶有其他非零 ID，未用來判斷整機型號。本輪報頭均未提供非空 `device_sn`，設備由指定的 MQTT 主題區分。這次實測支持該台 R655 與產品 ID 相符，仍需依靠前綴區分 UPS 子型號。

原始指標未見帳密、Basic 認證值或完整 SN。`/metrics` 只有一條設備會話，未輸出 `ecoflow_device_info`。測試程序及 MQTT 連線已停止。未獨立確認手機 App 狀態，未觀察到核心欄位過期，未做停復電、斷網、通知或長期運行驗證。其他設備、固件和地區仍待驗證。

### 本機離線驗證

- macOS Python 3.13 通過 116 項 exporter 和 58 項 Mac 工具離線測試。覆蓋五組前綴、缺失及未知 ID、明確的 0、跨設備報頭、同一封包中的衝突、快取排除、重連與回收。Mac 使用不含 Prometheus 的獨立環境，驗證摘要和舊記錄回放。
- 按 Dockerfile 複製白名單中的執行檔案。比較 v0.4.0（`3fb5320`）和本版在合成 R655、R654 目標的啟動、空值、即時讀數、AC 變化、快取、過期與斷線。除新增的 `ecoflow_device_info` 外，16 份設備快照共 766 個樣本的名稱、標籤和值一致。
- 本機回環模擬登入、領取憑據和 MQTT 3.1.1 伺服器。使用 Paho、SessionPool 和 HTTPS Basic Auth 抓取三台合成設備，MQTT 和 HTTPS 均驗證 TLS 憑證與名稱。R655 可就緒，retained 衝突不影響讀數。收到即時衝突後變為 `model_conflict`，移除物理量且未累加 AC 中斷。R631 及僅依產品 ID 推測的設備均為 `unsupported_model`，未發送 GET。`/metrics` 沒有設備資訊，日誌及原始指標未見合成憑據或完整 SN。
- promtool 3.17.0 通過指標、8 條告警規則及規則測試。解析 [Grafana 範例](../../examples/grafana.json) 的 23 條查詢，設備資訊表的 13 組合成情境通過，包括同名設備、切換設備、狀態變更和舊版缺值。Compose 2.39.4 通過基礎設定、TLS 開關和 HTTPS 覆蓋檔校驗。

本機驗證使用原生 Python。容器建置與 Linux AMD64、ARM64 驗收由[發布流程](../../.github/workflows/publish-container.yml)執行。

### 使用指南與儀表板驗證

以 v0.4.0 標籤的原始碼啟動本機 HTTP 服務，保留正式的請求解析、會話池和指標輸出，使用合成採集器取代雲端。Prometheus 3.17.0 載入當時使用 v0.4.0 的設備任務，僅替換測試埠及三個佔位符。六項查詢均符合預期，包括 AC 旗標為 0 時 `probe_success=1`，以及 33,772 Wh 換算為 33.772 kWh。Compose 2.39.4 解析基礎檔、HTTPS 覆蓋檔和指南的環境變數範例。

[儀表板預覽](../assets/grafana.png)使用 Grafana 12.3.3 載入 v0.5.0 的 17 個面板，資料來自本機 Prometheus 的合成序列。已確認設備表顯示別名、RIVER 3 UPS、RIVER 3 及 `sn_and_product_id`，AC 中斷 18 分鐘期間採集維持正常。這次文件驗證沒有啟動 Docker 容器、連線到真實設備或測試通知送達。

## v0.4.0 · 原生 AC 輸出累計電量 · 2026-12-14

### 開發前的實機協議觀察

兩台中國區 RIVER 3 UPS（R655）以 TLS 連線，觀察約 10 分鐘。只統計非快取 property，另行排除 14 則讀取回覆。檢查 [顯示封包](../../vendor/ef_river3.proto)（254/21）的 `display_statistics_sum.list_info`，在 `statistics_object=2` 的項目讀取明確存在的 `statistics_content`。按各台第一筆及最後一筆讀數的本機接收時間，對照同期 AC 輸出功率絕對值的積分。

| 設備 | 含統計清單的即時封包 | 比對時長 | 原生讀數增量 | 輸出功率積分 |
|---|---:|---:|---:|---:|
| A | 21 | 約 569 秒 | 15 | 15.08 Wh |
| B | 38 | 約 615 秒 | 32 | 32.05 Wh |

設備 A 自行補電期間，另取 75.7 秒的區間比較。採集端的 AC 輸入功率積分約 7.92 Wh，輸出約 2.00 Wh，原生讀數增加 2。這支持每單位約為 1 Wh 的 AC 輸出電量。未使用獨立電表校準，未驗證累計起點、跨日、設備重啟及溢出。AC 輸入和光伏統計項缺少數值，123 個即時 BMS 心跳也未見兩項充放電累計電量，不能將缺值視為零。

### 發布前的本機離線驗證

- 使用合成 Protobuf 和假時鐘驗證缺值、明確的 0、重複項、讀數回落、快取、獨立過期、斷線與補讀。macOS Python 3.13 通過 106 項 exporter 測試及 53 項 Mac 工具測試。
- 在本機回環網路模擬登入、憑據和 MQTT 伺服器。以 Paho、TLS、SessionPool 及 HTTPS Basic Auth 抓取 `/probe`，確認同一則合成上報同時顯示 12,345 Wh 和 86.5 W。`/metrics` 不含設備電量。另以 [HTTP 測試](../../tests/test_exporter.py) 核對兩台設備的資料隔離。
- promtool 3.17.0 通過合成指標檢查、8 條既有告警規則和規則測試。解析 [Grafana 範例](../../examples/grafana.json) 的 22 條查詢，對新面板驗證有效值、零、過期、抓取失敗、別名重複、缺值和舊版 exporter 共 7 種情況。

本機離線驗證未連線真實設備，未在 Grafana 中匯入或檢查畫面，也未在本機建置或部署容器。上述實機資料只用於確認協議含義。

## v0.3.0 · 採集診斷、版本與共用協議 · 2026-12-14

### 同帳號三台合成設備

在 Linux ARM64 容器停用外部網路，只在容器回環介面啟動臨時 MQTT 3.1.1 測試伺服器和 exporter。以合成 API 取代 App 登入與領取憑據，實際執行 Paho 2.1.0、[採集器](../../ecoflow_exporter/collector.py)、[會話池](../../ecoflow_exporter/sessions.py) 和 [HTTPS Basic Auth](../../ecoflow_exporter/web.py)。MQTT 和 HTTPS 均驗證伺服器憑證及名稱。

| 合成上報或回應 | `ecoflow_collection_state` | `probe_success` | 診斷結果 |
|---|---|---:|---|
| 有效電量與 AC 旗標 | `ready` | 1 | 電量 65%，AC 旗標 1 |
| SUBACK 回傳 1、128 | `subscription_rejected` | 0 | `operation="get_reply"` 的返回碼為 128，正常項目沒有拒絕碼 |
| CONNACK 回傳 5 | `connect_rejected` | 0 | Paho 回呼將該碼映射為 135，記在 `operation="connect"` |

測試發現拒絕回呼與下一輪背景處理之間曾有約 0.5 秒的時間差，首次讀到拒絕狀態時可能還沒有返回碼。修正後在同一把鎖內更新狀態、返回碼、時間與計數。連續 5 輪測試中，第一次讀到拒絕時已有對應返回碼和 1 次失敗，重複斷線回呼不會再累加。

三台各有獨立的 MQTT 會話。另兩台被拒後重讀第一台仍為就緒。日誌和 exporter 原始輸出未包含合成帳密、SN、UID、Token 或 MQTT 憑據。真實部署時 `sn` 仍按原設計出現在抓取參數與採集端保留的目標標籤。

### 回歸與建置

- macOS Python 3.13、Linux ARM64 和 QEMU 模擬的 Linux AMD64 各通過 99 項 exporter 和 50 項 Mac 工具測試。[診斷測試](../../tests/test_diagnostics.py) 覆蓋登入、取得憑據、連線、訂閱、逾時、斷線、早於 SUBACK 的即時上報、臨界時間、恢復與版本遮蔽。
- 與 v0.2.0 對照空池、預熱、合法零值、資料過期、斷線及使用後的池統計。6 份快照中的 140 筆既有樣本名稱、標籤與數值均一致。
- 使用 3,840 組合成目標參數比對 v0.2.0 和新版[設定校驗](../../ecoflow_exporter/config.py)，接受及拒絕結果與有效設定一致。在隔離副本執行 Mac 的 `start.command` 並用選項 5 讀取合成資料，0% 和 AC 旗標 0 均正常顯示。
- 在臨時 Debian 13 環境以 Docker 26.1.5 和 Python 3.12.16 建置。兩個架構均以 `10001:10001` 運行，通過 [HTTP 與 HTTPS 容器檢查](../../.github/scripts/smoke-container.sh)。ARM64 以合成的完整提交 SHA 驗證版本指標，AMD64 驗證未指定提交時回傳 `unknown`。Compose 2.26.1 基礎檔及 HTTPS 覆蓋檔通過校驗，ARM64 上切換 HTTPS 與 HTTP 均達到 `healthy`。
- promtool 3.17.0 檢查會話池、拒絕和就緒三組指標，並驗證既有 8 條告警規則和規則測試。actionlint 與 ShellCheck 檢查本地建置流程及冒煙測試腳本。

**驗證範圍**　以上使用本機工作目錄，未使用個人憑據或真實設備。未驗證手機 App 退出後的長期運行、實際市電中斷及通知送達。沒有更改 MQTT 認證更新、重試等待、訂閱項目、按需補讀或每台設備一條會話的策略。

## v0.2.0 · AC 事件、可選告警、儀表板與雙架構容器 · 2026-12-14

### 兩次抓取間的 7 秒中斷

在臨時 Debian 13 ARM64 虛擬機內，使用本機建置的 Linux 容器。測試入口將雲端替換為合成訊息，執行映像內的 Collector、會話池和 HTTPS 服務。Prometheus 3.17.0 透過 Basic Auth 每 15 秒抓取 `/probe`，信任自簽公開憑證，並載入 [告警規則](../../examples/vmalert.yml)。首次接入後第 3 秒送入斷開，第 10 秒送入恢復。

| 查詢結果 | 第一次抓取 | 第二次抓取 |
|---|---:|---:|
| `ecoflow_ac_connected` | 1 | 1 |
| `ecoflow_ac_outages_total` | 0 | 1 |
| `ecoflow_ac_restores_total` | 0 | 1 |
| `ecoflow_ac_last_outage_duration_seconds` | 無樣本 | 7.007 |

兩個事件時間戳均有值，`EcoFlowACBriefInterruption` 進入 `firing`。測試沒有把告警送到外部。另以 [Protobuf 與假時鐘回放](../../tests/test_ac_events.py) 驗證重複訊息、初始值、快取、失聯、過期、跨時鐘變化、別名、設備隔離及回收行為。

### 建置與測試

- macOS Python 3.13、Linux ARM64 及以 QEMU 執行的 Linux AMD64 各通過 79 項 exporter 測試及 48 項 Mac 工具測試。Linux 兩組測試在 Docker 內停用網路執行。未使用真實帳密、設備或鑰匙圈。
- Docker 26.1.5 兩架構均建置成功。基礎映像 `python:3.12-slim-bookworm` 從 Docker 官方映像的 ECR Public 來源取得，與 Docker Hub 核對索引摘要一致。兩種映像均以 `10001:10001` 執行，未包含本機設定、密鑰、範例、抓取配置或測試檔案。
- [容器檢查](../../.github/scripts/smoke-container.sh) 在兩個架構均通過。一次性產證後私鑰為 `10001:10001`、`0600`，服務唯讀掛載。HTTP 和 HTTPS 均確認 `/healthz`、空池統計、`/readyz` 回 503、無認證 `/probe` 回 401、容器健康檢查和正常停止。另以 Compose 2.26.1 實測同一組檔案在 HTTPS 與純 HTTP 之間切換，兩次均達到 `healthy`。
- [規則測試](../../examples/vmalert.test.yml) 的 8 組情境通過 promtool 3.17.0 和 VictoriaMetrics 1.158.0 的 vmalert、vmalert-tool 檢查。已在隔離的 Grafana OSS 12.3.3 匯入 [15 個面板](../../examples/grafana.json)，21 條查詢經 Grafana API 取回 Prometheus 資料，另以 6 組合成情境完成 126 項查詢檢查。未對瀏覽器畫面做人工驗收。
- [發布流程](../../.github/workflows/publish-container.yml) 已通過 actionlint、ShellCheck 和本機標籤模擬。metadata-action 對 `v0.1.1` 和 `v0.2.0` 均未生成 `latest`，而 `main` 會生成。Gitleaks 8.30.1 掃描本機可達提交及候選公開檔案未發現密鑰。未觸發遠端 Actions 或發布映像。

**實機邊界**　尚未在本版以真實設備對照市電中斷、恢復、旗標上報延遲與最終通知送達。也未重新確認手機 App 完全退出時的長期運行。下方早期開發記錄中的容器驗證缺口已由本節補上。

## v0.2.0 開發版 · 匯出端 TLS 開關與容器產證入口 · 2026-12-14

- macOS 上用相同的憑證檔分別設 `EXPORTER_TLS_ENABLED=true` 和 `false`，原生 Python 進程與健康檢查分別使用 HTTPS 和 HTTP。開啟 TLS 但缺少檔案時退出碼為 2。Compose 2.39.4 通過預設值、顯式開關及舊覆蓋檔合併檢查。
- 以映像中的程式檔案在本機執行 `--generate-tls`，驗證只產生證書與私鑰、名稱設定、禁止覆寫及停用網路服務。根目錄 71 項和 Mac 工具 48 項離線測試通過。容器內 root 移交新私鑰權限的行為以 mock 驗證。此機無 Docker 引擎，未實跑 Linux 容器。
- 使用 Prometheus 3.17.0 和 vmagent 1.158.0 原生抓取，HTTP、HTTPS 嚴格驗證及 HTTPS 跳過驗證三種情形均取得兩台合成設備的獨立讀數。嚴格驗證模式下，使用錯誤的名稱或不受信任的憑證時兩者均拒絕連線，沒有傳送 HTTP 請求。沒有修改使用者的採集設定或連線真實設備。

## v0.2.0 開發版 · 自簽 HTTPS 直連 · 2026-12-14

- [自簽工具](../../scripts/generate_tls.py) 分別使用 macOS 的 LibreSSL 3.3.6 及 OpenSSL 3.6.4 通過 8 項傳輸測試。含 DNS 和 IP SAN、私鑰 `0600`、拒絕覆寫、未受信任的憑證、錯誤名稱及只有 CN 的憑證。根目錄 68 項、Mac 工具 48 項離線測試通過。
- 原生 Python 啟動 `0.2.0-dev`，以 `curl --cacert` 與 `--healthcheck` 驗證 HTTPS。錯誤名稱時健康檢查失敗，私鑰不存在時拒絕啟動，SIGTERM 可正常停止。Compose 2.39.4 基礎配置及 HTTPS 覆蓋檔均通過解析，已核對唯讀掛載與環境變數。此 Mac 無可用 Docker 引擎，未驗證 Linux 容器實際掛載及權限。
- Prometheus 3.17.0 和 vmagent 1.158.0 在回環網路直接連線合成設備。以 IP 抓取、`server_name: ecoflow-exporter` 校驗 DNS SAN，`ca_file` 只含工具產生的公開憑證。HTTP 和 HTTPS 搭配明文及讀檔的四種組合均通過，下節的雙設備讀數、標籤和 remote write 檢查也通過。
- 分別改用另一張同名憑證及錯誤的 `server_name`，兩種採集端都顯示 `down`，未收到 `/probe` 請求，也未建立設備會話。將兩張同名公開憑證以不同順序合併為信任檔後，兩種採集端均可成功驗證。未在正式環境換證或登入 EcoFlow。

## 開發版 · Basic Auth 與獨立 sn 標籤 · 2026-12-14

- macOS 回環測試使用 Prometheus 3.17.0 和 vmagent 1.158.0。同一個 job 配置兩台合成設備，分別測試 HTTP、HTTPS 搭配 YAML 明文或獨立憑據檔的四種組合。`promtool check config` 與 vmagent 嚴格配置檢查均通過。
- 兩個客戶端的兩個目標均為 `up`。每次 Basic 標頭都只包含帳號和 App 密碼，抓取參數只有 `sn` 和 `device_name`。反覆抓取共建立兩條會話，每台一條。未連線真實設備或 EcoFlow 雲端。
- vmagent 以 remote write 寫入本機 Prometheus，另加測試標籤與直接抓取的樣本區分。兩條路徑查得的電量都分別為 12.5% 和 88.5%，`sn`、`instance` 和 `device` 均與各自設備一致，沒有 `exported_sn`。
- `sn` 在設定頁、目標頁、抓取 URL 和入庫標籤可見。目標 API 和本次採集端日誌未見合成帳密或完整 Basic 編碼。明文設定時，Prometheus `/api/v1/status/config` 和 vmagent `/config` 顯示帳號並遮蔽密碼。讀檔時兩者均未顯示帳密。
- 根目錄 64 項、Mac 工具 48 項離線測試通過。已核對 README 中的 job 與 [範例](../../vmagent.yml) 一致。基礎 Compose 和 HTTPS 覆蓋檔通過 `config --quiet`，此次未啟動容器。

## 歷史開發版 · Basic Auth · 2026-12-13

這次測試使用已撤回的組合使用者名稱。關於 SN 的傳遞與可見範圍，以 2026-12-14 的結果為準。

- 在 macOS 使用 Prometheus 3.17.0 與 vmagent 1.158.0，各以 HTTP 及 HTTPS 抓取新版 exporter。分別測試 YAML 明文與獨立憑據檔，兩個客戶端都能傳入包含中文、冒號、井號及單引號的合成密碼。`promtool check config` 與 vmagent 嚴格配置檢查均通過。
- 明文模式下，Prometheus `/api/v1/status/config` 和 vmagent `/config` 均可見包含帳號與 SN 的使用者名稱，密碼有遮蔽。使用憑據檔時，這兩個配置端點均未顯示帳號、SN 和密碼。
- 每種模式的兩個客戶端都顯示 `up`，每個客戶端至少抓取兩次，相同設備共用一條會話。實際抓取路徑為 `/probe`，只有 `device_name` 一個參數，值為 `home-ups`。Prometheus 查得合成的 12.5% 電量，業務標籤為 `device`、`instance` 和 `job`。目標 API 與採集日誌中未命中合成帳號、密碼、完整 SN 或 Basic 編碼。
- 另一項使用憑據檔的回環測試確認 vmagent 不跟隨 302 跳轉，`/targets`、`/api/v1/targets`、`/service-discovery`、`/config` 及寫入本機測試接收器的設備指標未顯示合成憑據。
- 根目錄 63 項、Mac 工具 48 項離線測試通過。[傳輸測試](../../tests/test_transport.py) 用本機 socket 模擬不同來源地址，確認程式不按地址推斷 HTTP 或 HTTPS。TLS 主機名稱錯誤時驗證失敗，憑證配置不完整時拒絕啟動。
- 基礎 Compose、指定宿主機發布 IP 及 HTTPS 覆蓋檔均通過配置檢查。按 Docker 白名單複製原始碼後，原生啟動、健康檢查、無憑據 `/probe` 回 401 及 SIGTERM 停止均通過。Gitleaks 掃描公開工作檔與本機 Git 歷史未檢出密鑰。
- 本次無真實 EcoFlow 登入。未測試實際 VPN 通道、跨機網路、正式代理或此開發版的 Linux 容器。HTTP 本身不加密 Basic 標頭，部署者需自行確認傳輸通道是否可信。

## v0.1.1 · 2026-12-13

以下是本機原始碼的結果。環境為 macOS、Python 3.13、中國區 RIVER 3 UPS。兩次都使用 macOS 根證書驗證 HTTPS 和 MQTT TLS，監聽 `127.0.0.1:9098`，每次從實際 `/probe` 回應解析指標，未直接讀取會話池。測試均已停止。

| 觀測項目 | 一般驗證 | 過期恢復驗證 |
|---|---:|---:|
| 持續時間 | 150 秒 | 224 秒 |
| 本機 HTTP 200 且格式通過 | 15 次 | 224 次 |
| 登入／取得 MQTT 憑證／連線 | 1／1／1 | 1／1／1 |
| MQTT 訊息／含即時指標 | 79／76 | 137／131 |
| 缺資料補讀／過期補讀 | 2／0 | 4／1 |
| 解碼、授權、補讀入隊錯誤與重連 | 均為 0 | 均為 0 |
| 結束時電量與 AC 旗標 | 均有效 | 均有效 |
| 指標中發現本機帳密或完整 SN | 無 | 無 |

- 一般驗證第 50 秒仍未就緒，第 80 秒已就緒。最後一筆回應中 AC 旗標距接收約 88 秒。這輪沒有觀察到過期。
- 第二輪每秒抓取一次本機 HTTP。第 90 秒時電量已可用，仍缺 AC 旗標。第 120 秒已就緒。其後 AC 旗標的接收年齡超過 120 秒，`probe_success` 下降，過期補讀計數增加 1 次。恢復就緒時電量與 AC 旗標的接收年齡均約 1 秒。全程沒有重連。這次觀察證實了過期、補讀及恢復的時序，無法排除設備自行上報的可能。
- 手機 App 狀態未獨立確認。未做實際斷電、復電或斷網操作，未驗證告警送達。歷史登入失敗的根因仍不確定。
- 實機期間另修正同一封包內的衝突值合併、Mac 工具取時競態，並收緊恢復驗收以排除入隊失敗。這幾項由離線測試和程式碼複核確認。第二輪記錄的入隊錯誤為 0，符合收緊後的條件。

### 離線與部署檢查

- 根目錄 54 項與 Mac 工具 48 項測試全部通過。詳見 [測試方法](testing.md)。會話容量 2 時，3 個目標輪流抓取 5 輪只建立 2 條會話，拒絕超額請求 5 次，未驅逐活躍會話。
- 使用獨立版 Docker Compose 執行 `config --quiet`，核對預設埠 9098 與 30 秒停止寬限。檢查 YAML、Dockerfile 複製清單和 Python 3.12 語法。
- 依 `.dockerignore` 白名單複製執行檔案，在隔離目錄以 Mac 原生 Python 啟動。空池下 `/healthz` 和 `/metrics` 回 200，`/readyz` 回 503，缺少參數的 `/probe` 回 400。SIGTERM 後以 0 結束。
- 本機沒有 Docker 引擎。尚未建置或執行這版的 Linux 容器，也未在 VM／CT 或正式 vmagent 上部署。
- 本機測試輸出位於被忽略的 `.agents/validation/live/` 和 `.agents/validation/recovery/`。受 Git 追蹤與待加入的公開檔案未發現本機手機號、設備 SN 或常見私鑰標記。vmagent 相容模式仍將憑據置於查詢參數，須限制存取。

## 歷史記錄 · v0.1.0 及會話池改造

2026-10-24 至 2026-10-27。

### Mac 純訂閱與登入記錄

2026-10-24 首次中國區實測通過 App 登入與 MQTT 憑證取得，但 broker 在 CONNECT 階段回覆 Not authorized。測試工具將 client ID 從上游未使用的長格式改為登入流程使用的 `ANDROID_<32位隨機十六進位>_<UserID>`，未更改登入、broker 或憑證用法。後續成功訂閱並取得即時資料。結果檔增加 `reason` 與 `auth_profile` 以辨識測試版本。

另一次純訂閱在 17:22:35 成功，17:23:19 開始出現指標，17:25:37 收到最後一次指標。期間曾開啟手機 App 的設備頁。這次觀察支持 App 可能觸發短暫上報的假設，未能證明固定租期或具體觸發指令。

### 自動化測試

舊版測試曾覆蓋下列項目。

- 環境變數及 `_FILE`、密碼空白保留、設定錯誤不回顯敏感內容。
- 中國區手機號登入格式、MQTT broker 網域檢查。
- HTTP `/probe`、`/metrics`、`/healthz`、`/readyz`；相同配置 scrape 不觸發重複登入。
- 快取／retained／get_reply 不刷新即時資料；缺失與過期數值不補 0。
- 原生 AC 旗標、最新 SOC 候選、AC 輸出功率絕對值。
- 無資料、必要 AC 旗標缺失、資料過期才 GET；正常資料不固定輪詢。
- 斷線清除舊 session 的有效數值；網路重連復用登入／MQTT 憑證並退避。
- MQTT 授權拒絕後刷新憑證，避免反覆密碼登入。
- 主機時鐘回撥後不把未來時間戳當成有效當前讀數。
- `/probe` 配置指紋復用、不同密碼/SN 分離、並發首次請求去重、idle TTL 回收與過期重建。
- `/probe` scrape 不會將密碼或完整 SN 放進 exporter metrics。

執行：

```sh
python -m unittest discover -v
```

### 真實設備、原生 HTTP 端到端測試

使用既有已授權的中國區 RIVER 3 UPS 設定，從 Mac 鑰匙圈在測試進程記憶體中載入密碼；帳密、SN、token 不寫入交付包。

| 項目 | 結果 |
|---|---|
| 本機 HTTP 監聽 | `127.0.0.1:9098` |
| 測試時長 | 150 秒 |
| 本機 HTTP 抓取 | 15 次，HTTP 200，可解析 Prometheus exposition |
| 結束時 SOC／AC 旗標 | 均有效且未過期 |
| MQTT 訊息 | 110 筆 |
| 含即時指標的訊息 | 85 筆 |
| 啟動無資料 GET | 1 次 |
| 過期 GET | 0 次 |
| App 登入／MQTT 憑證取得 | 各 1 次 |
| 解碼／授權／讀取錯誤 | 0 次 |
| 帳密、完整 SN 出現在 metrics | 未出現，逐次抓取驗證 |

這份 150 秒真實設備記錄早於 `/probe` session pool 改造。2026-10-27 使用新 `/probe` 路徑重跑時，15 次 scrape 都收到 HTTP 200，但 EcoFlow login 階段連續回 network error，未建立 MQTT session，故沒有即時資料；測試進程已停止，沒有留下背景服務。當時 API 主機可達，登入 POST 未成功。

`validation/live_smoke.py` 會將每次結果摘要寫到被忽略的 `.agents/validation/live/summary.json`，包括失敗情況。舊版摘要和指標樣本只保留在本機的 `.agents/validation/`。

### Docker 與 vmagent 設定

- `compose.yaml`、`vmagent.yml` 的 YAML 解析及關鍵配置一致性檢查通過。
- Dockerfile 的 COPY 來源均存在，映像 build context 使用白名單，排除 `.env`、secrets、Mac 設定及採集日誌。
- Python 原始碼符合 Python 3.12 語法；原生測試使用 Mac Python 3.13。
- 本機沒有 Docker CLI／daemon，**尚未實際 build 或運行 Linux 容器**。
- 沒有部署、改動任何 VM／CT，也未建立或提交 PR。
