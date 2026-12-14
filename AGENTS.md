# EcoFlow Exporter 開發指南

適用於整個倉庫。先看 [README](README.md) 了解使用方式，再看 [待辦清單](docs/development/roadmap.md) 和 [驗證記錄](docs/development/validation.md) 確認已知問題與實測範圍。待辦清單是候選工作，按本次任務的範圍處理。

[英文首頁](README.md)、[簡體中文](README.zh-CN.md) 與 [繁體中文](README.zh-TW.md) 的語言切換連結、命令、指標與設定說明需保持同步。開發文件由 [CONTRIBUTING.md](CONTRIBUTING.md) 導覽。

## 先找到需要改的位置

| 要改的行為 | 入口 | 主要驗證 |
|---|---|---|
| CLI、版本、設定、HTTP | [exporter.py](exporter.py)、[build_info.py](ecoflow_exporter/build_info.py)、[config.py](ecoflow_exporter/config.py)、[web.py](ecoflow_exporter/web.py) | [test_config.py](tests/test_config.py)、[test_transport.py](tests/test_transport.py) |
| 帳號登入、MQTT 與重試 | [cloud.py](ecoflow_exporter/cloud.py)、[account.py](ecoflow_exporter/account.py)、[mqtt_session.py](ecoflow_exporter/mqtt_session.py) | [test_account_recovery.py](tests/test_account_recovery.py)、[test_shared_broker.py](tests/test_shared_broker.py) |
| 會話池與設備生命週期 | [collector.py](ecoflow_exporter/collector.py)、[sessions.py](ecoflow_exporter/sessions.py) | [test_exporter.py](tests/test_exporter.py)、[test_pool.py](tests/test_pool.py)、[test_account_pool.py](tests/test_account_pool.py)、[test_live_smoke.py](tests/test_live_smoke.py) |
| 協議解碼、唯讀請求 | [protocol.py](ecoflow_exporter/protocol.py)、[schema](vendor/ef_river3.proto) | [test_protocol.py](tests/test_protocol.py) 的合成 Protobuf，覆蓋缺欄位、明確的 0 和巢狀欄位 |
| 新鮮度、補讀、Prometheus 輸出 | [recovery.py](ecoflow_exporter/recovery.py)、[metrics.py](ecoflow_exporter/metrics.py) | [test_metrics.py](tests/test_metrics.py)、[test_diagnostics.py](tests/test_diagnostics.py) 與會話測試 |
| AC 事件、告警與儀表板 | [collector.py](ecoflow_exporter/collector.py) 的 `_ACEvents`、[metrics.py](ecoflow_exporter/metrics.py)、[examples](examples/) | [事件回放](tests/test_ac_events.py)、[規則測試](examples/vmalert.test.yml) |
| Mac 探測、摘要、鑰匙圈 | [probe](probe/ecoflow-wifi-cloud-probe/README.md) | 該目錄的 `test_*.py` |
| 部署、抓取、發布 | [Compose](compose.yaml)、[vmagent](vmagent.yml)、[Dockerfile](Dockerfile)、[Actions](.github/workflows/publish-container.yml) | 配置解析、容器啟動、HTTP 和標籤檢查 |

## 採集行為

- 目標是手機 App 退出後仍能監測中國區 RIVER 3 UPS 的電量與 AC 接入。僅允許對指定設備的固定 `/thing/property/get` 發送唯讀請求，保留空 Protobuf GET。不要加入任意 topic、設備控制或設定寫入。
- 等 MQTT 訂閱成功，再根據缺值或過期狀態補讀。正常推送期間不固定輪詢。每次嘗試都遵守冷卻時間，包括本地發送失敗。
- 只用有效的非快取 property 更新欄位。retained、`get_reply` 和雲端快照不能刷新即時讀數。分別計算欄位年齡，斷線清除舊會話的即時值。記錄的是本地接收時間。
- 有效的 0% 和 AC 旗標 0 必須保留。未知、過期或斷線時省略物理數值，透過可用性指標表達缺值。AC 狀態只看原生旗標，不能用 0 W、0 V 或 MQTT 失聯推導停電。
- AC 變化在接收時記錄。收到第一個有效值時只建立基準。中斷後不可跨越失聯或過期區間配對。設備會話內 MQTT 重連保留歷史，回收或程序重啟才重新累計。範例規則和儀表板獨立於 exporter，不自動部署。
- 正式入口是 `SessionPool`。設備指標在 `/probe`，池統計與版本在 `/metrics`。維持相同目標併發抓取只建立一條會話。變更名稱、單位、標籤或查詢參數時，同步更新範例、遷移說明與測試。
- 設備診斷的狀態、失敗原因與訂閱項目只用固定值。不得將原始雲端訊息放入標籤或日誌。只有核心資料更新且電量與 AC 都新鮮時才能刷新最近成功時間。保持原有重連總數與按原因分組的計數之和相同。
- 兩個入口共用 [協議與唯讀請求](ecoflow_exporter/protocol.py)、[補讀與有效性判斷](ecoflow_exporter/recovery.py) 和根目錄的 `vendor/`。Mac 工具以 [shared.py](probe/ecoflow-wifi-cloud-probe/shared.py) 匯入，無須安裝 Prometheus 套件。更新第三方 schema 時保留 [NOTICE](NOTICE) 與 [授權](vendor/LICENSE)，勿直接手改生成的 `*_pb2.py`。

## 本機資料與憑據

- vmagent／Prometheus 透過 Basic Auth 傳入帳號和密碼，支援明文與憑據檔。Exporter 不持久化帳密。`sn` 是普通目標標籤，採集端複製到 `__param_sn` 並保留原標籤。Exporter 不重複輸出 `sn`。HTTP、HTTPS 由使用者選擇，不做來源 IP 或網段推斷。修改時驗證 [傳輸測試](tests/test_transport.py)、基礎 Compose 與 [HTTPS 覆蓋檔](compose.https.yaml)，確認帳密不出現在抓取 URL 或最終標籤。
- [自簽工具](scripts/generate_tls.py) 在部署前執行，私鑰保留在 exporter 主機。測試產證時用臨時目錄，避免碰觸部署用的 `secrets/`。校驗 SAN 和憑證信任，確認錯誤名稱和未受信任的憑證均無法抓取。
- 臨時腳本、草稿、調查筆記、虛擬環境、樣本、測試輸出和交付包放在根目錄 `.agents/`。按用途放入 `notes/`、`work/`、`probe/results/`、`validation/` 或 `artifacts/`。不要強制加入 Git，也不要放進 Docker build context、CI artifact 或發布包。
- 本機持久設定 `config/profile.json` 只存手機號、SN、區域和格式版本，權限為 `0600`。Mac App 密碼由鑰匙圈管理。保留已有設定和實測記錄，日常測試使用合成資料與 mock。
- 禁止把真實帳密、完整 SN、Token、私鑰、MQTT 憑據或帶參數的抓取 URL 寫進倉庫、日誌、測試樣本、錯誤訊息和對外報告。已追蹤的 `vmagent.yml`、`.env.example` 只用佔位符或憑據檔路徑。回報排查結果時遮蔽敏感值。
- 新增執行時模組時，同步維護 `.dockerignore` 白名單與 Dockerfile 的 `COPY` 清單。不要用 `COPY . .` 取代明確清單。

## 驗證

從倉庫根目錄執行。新環境可用與 Docker 一致的 Python 3.12，安裝兩份依賴後在同一個環境中跑離線測試。

```sh
python3 -m venv .agents/work/dev
.agents/work/dev/bin/python -m pip install -r requirements.txt -r probe/ecoflow-wifi-cloud-probe/requirements.txt
.agents/work/dev/bin/python -B -m unittest discover -s tests -p 'test_*.py' -q
.agents/work/dev/bin/python -B -m unittest discover -s probe/ecoflow-wifi-cloud-probe -p 'test_*.py' -q
```

- `tests/` 的 unittest discovery 不會涵蓋 Mac 測試。按改動範圍選擇測試，共用邏輯變更要跑兩組。測試勿依賴真實帳號、外部 MQTT 或鑰匙圈。
- 部署改動用 `docker compose config --quiet` 檢查。測本地程式碼時先用 `docker build -t ecoflow-exporter:local .` 自建映像。倉庫的 Compose 預設拉取 GHCR，無法驗證尚未發布的程式碼。
- [實機腳本](validation/live_smoke.py) 使用真實憑據並連線雲端，只在實機測試任務中執行。分別記錄 HTTP 可抓取、登入、訂閱、即時 SOC／AC、過期恢復和實際掉電對照。缺少哪一層的證據就明確標示，禁止關閉 TLS 驗證來通過測試。

## 交付與上游 PR

- 修改前後檢查 `git status --short`。提交前檢查 `git diff --check`、`git diff --cached --check` 和 `git diff --cached --name-only`。`git ls-files -- .agents/` 應無輸出。只選取本次任務的檔案，保留使用者既有修改。
- 更新 [待辦清單](docs/development/roadmap.md) 時附上對應測試或驗證記錄。公開文件採用相對連結，不寫本機絕對路徑或私人對話。
- 推送 `main` 或 `v*` 標籤會觸發 GHCR 發布。交付時說清楚是否有提交、推送、發布或部署。
- 除非使用者明確要求向上游提交 PR，否則不得建立或提交 PR，包含草稿。實作、提交、推送或執行既定流程都不構成 PR 授權。
- 使用者明確要求提交 PR 時，先詢問並取得對具體來源分支的明確確認。不得預設目前分支或根據歷史任務自行選擇。
