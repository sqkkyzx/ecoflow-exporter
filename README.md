# EcoFlow RIVER 3 UPS Exporter

透過 EcoFlow App 的雲端 MQTT 取得電量、AC 接入狀態與功率，提供 Prometheus 格式的指標。適合用 vmagent 或 Prometheus 持續監測，希望手機 App 退出後仍能收到低電量和 AC 狀態告警的使用者。

主要驗證機型是中國區 **睿 RIVER 3 UPS（R655）**。R654 可用相同 schema 試驗，其他機型、區域和韌體尚未驗證。這是非官方的唯讀工具，依賴設備 Wi-Fi、網際網路與 App 私有介面。

```text
RIVER 3 UPS → EcoFlow 雲端 MQTT → exporter :9098/probe ← vmagent → VictoriaMetrics
                                                                  ↓
                                                         vmalert / Grafana
```

**v0.1.1** 已支援 CMS 心跳中的巢狀電量。沒有有效 SOC 或 AC 旗標時會按需補讀，每次抓取以同一份快照計算 `probe_success` 和各項讀數。

**目前的限制**　Exporter 只保留最新狀態。兩次抓取之間發生又恢復的 AC 中斷可能漏報。雲端、網路或設備失聯時要另設資料中斷告警。詳見 [已知問題與待辦](TODO.md)。

## 1. 在可信網路啟動 Docker

準備已綁定 Wi-Fi 的設備、中國區 App 手機號、App 密碼和完整 SN。密碼不能用簡訊驗證碼替代。部署主機需要能連到 EcoFlow 的 HTTPS API 與雲端 MQTT broker。

[Compose](compose.yaml) 只啟動 exporter，預設拉取 `ghcr.io/sqkkyzx/ecoflow-exporter:latest`，以非 root 身分執行，支援 Linux amd64 和 arm64。vmagent、儲存和告警服務沿用現有部署。

若要測試本機原始碼，請在專案根目錄執行 `docker build -t ecoflow-exporter:local .`，再執行 `docker run --rm -p 127.0.0.1:9098:9098 --stop-timeout 30 ecoflow-exporter:local`。預設 Compose 的 `latest` 只包含已發布的程式碼。

> **先限制存取範圍。** 預設 Compose 會將 `9098` 發布到宿主機所有介面。Exporter 沒有內建 HTTP 認證或 TLS。若 vmagent 直接在同一宿主機執行，可在部署副本將 `ports` 的映射改為 `"127.0.0.1:9098:9098"`。若兩個容器共用 Docker 網路，可移除對外埠映射並用服務名稱抓取。跨主機時限制來源，使用受保護的網路或 TLS 反向代理，停用含查詢參數的存取日誌。

在部署目錄執行以下命令。預設值已可啟動，若需要調整，可先從 [.env.example](.env.example) 建立私有的 `.env`。該檔只設定全域參數，不會載入設備帳密或 Mac 鑰匙圈。

```sh
docker compose config --quiet
docker compose pull
docker compose up -d
docker compose ps
docker compose logs --tail 30 ecoflow-exporter
```

保留預設埠映射時，在宿主機檢查服務。啟動初期尚未收到抓取請求，會話數為 0 是正常現象。

```sh
curl -fsS http://127.0.0.1:9098/healthz
curl -fsS http://127.0.0.1:9098/metrics
```

## 2. 讓 vmagent 抓取設備

第一個參數合法的 `/probe` 請求會開啟背景採集。必填參數為 `account`、`password` 和 `sn`，另可傳 `device_name` 和 `api_host`。目前只傳別名無法登入。

**請在倉庫外的私有設定檔中填寫資料。** 將下列 job 合併到既有的 `scrape_configs`，保留原來的 remote write 設定。讓執行 vmagent 的帳號能讀取設定，限制其他使用者存取。範例使用共用 Docker 網路中的服務名稱。若改用宿主機 IP 或自訂埠，請同步修改 `targets`。

```yaml
scrape_configs:
  - job_name: ecoflow
    metrics_path: /probe
    scrape_interval: 15s
    scrape_timeout: 5s
    static_configs:
      - targets: ['ecoflow-exporter:9098']
        labels:
          account: 'YOUR_CN_PHONE_NUMBER'
          password: 'YOUR_ECOFLOW_APP_PASSWORD'
          sn: 'YOUR_DEVICE_SN'
          device_name: 'home-ups'
          api_host: 'api-cn.ecoflow.com'
    relabel_configs:
      - source_labels: [account]
        target_label: __param_account
      - source_labels: [password]
        target_label: __param_password
      - source_labels: [sn]
        target_label: __param_sn
      - source_labels: [device_name]
        target_label: __param_device_name
      - source_labels: [api_host]
        target_label: __param_api_host
      - source_labels: [device_name]
        target_label: instance
      - action: labeldrop
        regex: 'account|password|sn|device_name|api_host'
```

- 每台設備各加一個 `static_configs` 項目，指定唯一且不含個資的 `device_name`。同一容器裡的 `localhost` 指向容器自身。
- 上例以別名作為 `instance`，並刪除原始帳密和 SN 標籤。倉庫的 [vmagent.yml](vmagent.yml) 保留舊版標籤，會將手機號寫入 `account`，將完整 SN 寫入 `instance`。切換前請更新依賴這些標籤的查詢和告警。
- **兩種配置都會將帳密和 SN 放入 HTTP 查詢字串。** `labeldrop` 只影響最終標籤。保護 vmagent 的設定、目標頁和日誌，不要分享完整抓取 URL。服務端憑據映射仍在 [規劃中](TODO.md)。
- 讓 vmagent 透過 `-promscrape.config` 載入私有設定並按現有方式重新載入。範例只抓取設備指標。如需觀察池容量，另用獨立 job 抓取同一主機的 `/metrics`，無需帳密。參考 [vmagent 文件](https://docs.victoriametrics.com/victoriametrics/vmagent/)。

## 3. 確認資料和告警

首次抓取可能已經 HTTP 200，但 MQTT 登入或訂閱還在進行。等幾輪抓取後，在 VictoriaMetrics 或 Prometheus 按設備檢查以下查詢。

| 查詢 | 判讀 |
|---|---|
| `up{job="ecoflow"}` | 1 表示抓取成功。0 表示抓取失敗，先查網路、埠與參數 |
| `probe_success{job="ecoflow"}` | 1 表示已連線和訂閱，並有新鮮、有效的電量和 AC 旗標 |
| `ecoflow_battery_soc_percent{job="ecoflow"} < 20` | 電量低於 20%，門檻可調 |
| `ecoflow_ac_connected{job="ecoflow"} == 0` | 設備原生 AC 接入旗標為 0。正式告警前以實機對照旗標與市電狀態 |
| `ecoflow_metric_available{job="ecoflow",metric="ac_connected"} == 0` | AC 資料未知或已過期，應獨立告警 |
| `absent_over_time(up{job="ecoflow",instance="home-ups"}[5m])` | 指定目標已有 5 分鐘沒有抓取狀態。依實際別名替換 `home-ups` |

用現有的 vmalert 或 Prometheus 規則處理低電量、AC 未接入、`probe_success == 0`、`up == 0` 和目標消失。依抓取間隔留出啟動寬限。Exporter 自身不推送通知。

### HTTP 端點

| 路徑 | 用途 |
|---|---|
| `/probe` | 單台設備的讀數與診斷。參數錯誤回 400，滿載時的新目標、服務停止中或會話啟動失敗回 503。雲端登入失敗仍可能回 200，請查 `probe_success` |
| `/metrics` | 會話池統計，包括 `ecoflow_exporter_sessions` 和建立、復用、回收、拒絕計數 |
| `/healthz` | 服務存活檢查，供 Docker 使用 |
| `/readyz` | 至少一台設備有有效 SOC 和 AC 旗標時回 200，否則回 503。多台設備應各自查 `probe_success` |

### 資料更新與指標

`device` 標籤來自 `device_name`，預設是 `river3`。每個欄位按本地接收時間獨立計算年齡，與設備實際採樣時間可能不同。失聯、過期或從未收到時會省略對應的物理數值，合法的 0 仍會輸出。**不能用 AC 輸入 0 W 推斷停電。**

| 指標 | 意義 |
|---|---|
| `ecoflow_battery_soc_percent`、`ecoflow_ac_connected` | 電量百分比、原生 AC 接入旗標（1 接入，0 未接入） |
| `ecoflow_ac_input_power_watts`、`ecoflow_ac_output_power_watts` | AC 輸入、輸出功率，輸出取絕對值 |
| `ecoflow_total_input_power_watts`、`ecoflow_total_output_power_watts`、`ecoflow_solar_input_power_watts` | 總輸入、總輸出及太陽能輸入功率 |
| `ecoflow_metric_available`、`ecoflow_metric_age_seconds`、`ecoflow_metric_last_received_timestamp_seconds` | 以 `metric` 標籤區分各欄位的可用性、年齡和上次接收時間 |
| `ecoflow_login_success`、`ecoflow_mqtt_connected`、`ecoflow_mqtt_subscribed` | 依序定位登入、MQTT 連線和訂閱階段 |
| `ecoflow_telemetry_available`、`ecoflow_last_live_received_timestamp_seconds` | 是否至少一項可用、上次收到可解碼的非快取資料時間 |
| `ecoflow_read_requests_total` | 按 `reason="no_data"` 或 `reason="stale_data"` 統計補讀嘗試 |
| `ecoflow_cached_messages_total`、`ecoflow_decode_errors_total` | 快取或回覆訊息數、解碼錯誤數 |

訂閱成功後，若電量缺失或超出 0–100%，且沒有其他有效電量來源，或 AC 旗標缺失或不為 0／1，會按 `no_data` 補讀。電量、AC 旗標或曾收到的 AC 輸入／輸出功率超過新鮮度門檻時，按 `stale_data` 補讀。同組內有有效且新鮮的讀數就不用補讀。預設接收滿 120 秒仍有效，超過才過期。

補讀只發送唯讀 Protobuf GET。嘗試後預設至少等待 30 秒，資料正常時不固定輪詢。retained 訊息、雲端快照和 `get_reply` 不會刷新即時資料。斷線後清除舊會話讀數並重連，授權失敗時限速重試。

### 全域設定

| 環境變數 | 預設值 | 用途 |
|---|---|---|
| `ECOFLOW_API_HOST` | `api-cn.ecoflow.com` | 可由目標的 `api_host` 覆寫 |
| `EXPORTER_PORT` | `9098` | Compose 預設映射宿主機同一埠 |
| `EXPORTER_LISTEN` | `0.0.0.0` | 原生執行時可調，Compose 中固定為容器內所有介面 |
| `ECOFLOW_STALE_SECONDS` | `120` | 單項資料的過期門檻，單位為秒 |
| `ECOFLOW_READ_COOLDOWN_SECONDS` | `30` | 嘗試補讀後再次嘗試的最短間隔 |
| `ECOFLOW_RECONNECT_MIN_SECONDS`、`ECOFLOW_RECONNECT_MAX_SECONDS` | `5`、`300` | 重連退避的起始值與上限，另有隨機延遲 |
| `ECOFLOW_AUTH_RETRY_SECONDS` | `300` | 授權失敗的重試等待設定 |
| `ECOFLOW_SESSION_TTL_SECONDS` | `300` | 閒置會話的存活時間，應明顯長於抓取間隔 |
| `ECOFLOW_MAX_SESSIONS` | `16` | 同時保留的目標會話數上限 |
| `LOG_LEVEL` | `INFO` | 日誌級別 |

相同 API 主機、帳號、密碼與 SN 會復用一條 MQTT 會話，變更顯示名不會建立新連線。不同設備或不同密碼各占一條。建立前先回收閒置達 TTL 的會話。若仍滿載，既有設備繼續採集，新目標收到 HTTP 503 和 `session pool full`，不會觸發登入。更換密碼時也需要可用名額。

如已額外抓取 `/metrics`，可用 `increase(ecoflow_exporter_sessions_rejected_total[5m]) > 0` 檢查容量不足。這個計數只包含滿載拒絕的請求。`ecoflow_exporter_sessions_evicted_total` 現在只統計閒置回收。停止服務時，所有會話共用 25 秒等待期限，Compose 預留 30 秒。

## Mac 探測與驗證範圍

在 Mac 雙擊 [start.command](probe/ecoflow-wifi-cloud-probe/start.command)。選 1 純訂閱，選 6 測試關閉 App 後的按需讀取，選 5 查看最近一次本地結果。手動輸入的密碼會顯示在終端。手機號和 SN 存在 `config/profile.json`（0600），密碼由 macOS 鑰匙圈管理。探測結果存於本機 `.agents/probe/results/`。

v0.1.1 已在 Mac 原生 Python 上透過 `/probe` 取得中國區 RIVER 3 UPS 的即時電量與 AC 旗標。150 秒內抓取 15 次，只登入一次。另一輪曾在第 90 秒仍缺 AC 旗標，第 120 秒已就緒，之後觀察到旗標過期、補讀和恢復。請為啟動留出時間，另看 [驗證記錄](VALIDATION.md) 確認測試邊界。

- [驗證記錄](VALIDATION.md) · [測試方法](docs/TESTING.md) · [Mac 探測說明](probe/ecoflow-wifi-cloud-probe/README.md)
- [採集設計](docs/FINAL_SOLUTION.md) · [檔案索引](docs/SOURCE_MAP.md) · [開發指南](AGENTS.md) · [待辦清單](TODO.md)
- [Apache-2.0 授權](LICENSE) · [協議來源與聲明](NOTICE) · [第三方授權](vendor/LICENSE)
