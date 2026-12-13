# 驗證記錄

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

- 根目錄 54 項與 Mac 工具 48 項測試全部通過。詳見 [測試方法](docs/TESTING.md)。會話容量 2 時，3 個目標輪流抓取 5 輪只建立 2 條會話，拒絕超額請求 5 次，未驅逐活躍會話。
- 使用獨立版 Docker Compose 執行 `config --quiet`，核對預設埠 9098 與 30 秒停止寬限。檢查 YAML、Dockerfile 複製清單和 Python 3.12 語法。
- 依 `.dockerignore` 白名單複製執行檔案，在隔離目錄以 Mac 原生 Python 啟動。空池下 `/healthz` 和 `/metrics` 回 200，`/readyz` 回 503，缺少參數的 `/probe` 回 400。SIGTERM 後以 0 結束。
- 本機沒有 Docker 引擎。尚未建置或執行這版的 Linux 容器，也未在 VM／CT 或正式 vmagent 上部署。
- 本機測試輸出位於被忽略的 `.agents/validation/live/` 和 `.agents/validation/recovery/`。受 Git 追蹤與待加入的公開檔案未發現本機手機號、設備 SN 或常見私鑰標記。vmagent 相容模式仍將憑據置於查詢參數，須限制存取。

## 歷史記錄 · v0.1.0 及會話池改造

2026-10-24 至 2026-10-27。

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
