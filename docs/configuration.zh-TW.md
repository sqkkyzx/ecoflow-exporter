# 設定 vmagent 或 Prometheus

[English](configuration.md) · [简体中文](configuration.zh-CN.md) · **繁體中文** · [返回首頁](../README.zh-TW.md)

每個 EcoFlow 帳號使用一個 `/probe` 抓取工作。同一工作中的設備共用帳密，各自使用獨立的序號（SN）與別名。可單獨抓取 `/metrics` 取得服務資訊，無需提供 EcoFlow 帳密。

請先核對[設備支援表](devices.zh-TW.md)。v0.8.0 支援 `R655`、`R651` 與實驗性的 `R654`。三者使用相同的抓取設定。請透過 `probe_success` 確認電量與 AC 狀態是否都有效且未過期。

## 準備帳密

將 [vmagent.yml](../vmagent.yml) 複製到倉庫外的私有目錄再編輯。帳號與 App 密碼保存在採集端。Exporter 只在會話記憶體中保留重連所需的帳密，不寫入磁碟。

中國區帳號使用 11 位手機號碼，可帶 `+86` 前綴。使用完整的 App 密碼，保留其中的冒號。簡訊驗證碼無法代替密碼。每個設備抓取工作從以下兩種方式中選擇一種。

**憑據檔。** 讓採集程序能讀取每個檔案。每個檔案只寫一行 UTF-8 文字，內容兩端不加引號。採集端在容器內執行時，將檔案以唯讀方式掛載到採集端容器。

```yaml
basic_auth:
  username_file: /run/secrets/ecoflow/home.username
  password_file: /run/secrets/ecoflow/home.password
```

**直接填寫。** 替換佔位符並保留單引號。內容中的單引號要寫成兩個單引號（`''`）。如果密碼開頭或結尾含空格，建議用這種寫法，避免採集端讀檔時移除空格。

```yaml
basic_auth:
  username: 'YOUR_CN_PHONE_NUMBER'
  password: 'YOUR_ECOFLOW_APP_PASSWORD'
```

`username` 與 `username_file` 二選一，`password` 與 `password_file` 二選一。Basic Auth 在 `Authorization` 標頭中傳送帳密，HTTP 不會加密帳密。完整 HTTPS 範例見[部署與 TLS](deployment.zh-TW.md)。

## 兩個帳號、三台設備

本例假設 vmagent 或 Prometheus 直接在 Docker 主機上執行。準備四個憑據檔，替換三個 SN 佔位符，依需要保留對應的工作與設備。如果已有設定，請將工作合併到 `scrape_configs`，保留現有全域設定與遠端寫入設定。

```yaml
scrape_configs:
  - job_name: ecoflow
    scrape_interval: 15s
    scrape_timeout: 5s
    scheme: http
    metrics_path: /probe
    follow_redirects: false
    basic_auth:
      username_file: /run/secrets/ecoflow/home.username
      password_file: /run/secrets/ecoflow/home.password
    static_configs:
      - targets: ['127.0.0.1:9098']
        labels:
          sn: 'YOUR_HOME_UPS_SN'
          instance: home-ups
      - targets: ['127.0.0.1:9098']
        labels:
          sn: 'YOUR_DESK_UPS_SN'
          instance: desk-ups
    relabel_configs:
      - source_labels: [sn]
        target_label: __param_sn
      - source_labels: [instance, device_name]
        separator: "\t"
        regex: '\s*\t(.*\S.*)'
        target_label: instance
      - source_labels: [instance]
        regex: '(.*\S.*)'
        target_label: __param_device_name
      - source_labels: [device_name]
        regex: '(.*\S.*)'
        target_label: __param_device_name

  - job_name: ecoflow-office
    scrape_interval: 15s
    scrape_timeout: 5s
    scheme: http
    metrics_path: /probe
    follow_redirects: false
    basic_auth:
      username_file: /run/secrets/ecoflow/office.username
      password_file: /run/secrets/ecoflow/office.password
    static_configs:
      - targets: ['127.0.0.1:9098']
        labels:
          sn: 'YOUR_OFFICE_UPS_SN'
          instance: office-ups
    relabel_configs:
      - source_labels: [sn]
        target_label: __param_sn
      - source_labels: [instance, device_name]
        separator: "\t"
        regex: '\s*\t(.*\S.*)'
        target_label: instance
      - source_labels: [instance]
        regex: '(.*\S.*)'
        target_label: __param_device_name
      - source_labels: [device_name]
        regex: '(.*\S.*)'
        target_label: __param_device_name

  - job_name: ecoflow-exporter
    scrape_interval: 15s
    scrape_timeout: 5s
    scheme: http
    metrics_path: /metrics
    follow_redirects: false
    static_configs:
      - targets: ['127.0.0.1:9098']
```

同一帳號新增設備時，在原工作內增加一組完整的 `targets` 和 `labels`。新增另一個帳號時，複製設備抓取工作，使用獨立的 `job_name` 與帳密，並一併調整告警與儀表板的工作篩選條件。若只需監控 exporter 服務，保留最後一個工作即可。它只採集會話統計與版本資訊，不會觸發 EcoFlow 登入。

## 一個帳號、三台設備

只保留上面的 `ecoflow` 工作，將其中的 `static_configs` 換成以下內容，保留完整的 `relabel_configs`。三台設備共用一個 exporter 位址，每台填入不同的 SN 與別名。

```yaml
static_configs:
  - targets: ['127.0.0.1:9098']
    labels:
      sn: 'YOUR_HOME_UPS_SN'
      device_name: home-ups
  - targets: ['127.0.0.1:9098']
    labels:
      sn: 'YOUR_DESK_UPS_SN'
      device_name: desk-ups
  - targets: ['127.0.0.1:9098']
    labels:
      sn: 'YOUR_OFFICE_SN'
      device_name: office-river
```

查詢 `up{job="ecoflow"}`，確認能看到三個不同的 `instance` 值。[儀表板](../examples/GRAFANA.md)與[告警](../examples/ALERTS.md)使用這些別名。請在目標消失告警規則中逐台列出預期別名。

## 目標標籤與區域

| 設定 | 填寫內容 | 作用 |
|---|---|---|
| `targets` | 採集端可連線的 exporter 位址 | 在同一 Docker 網路中使用 `ecoflow-exporter:9098`。`scheme` 要與服務協定一致。 |
| `sn` | 完整設備序號，8–40 位英文字母或數字 | 採集端將其複製到 `__param_sn`，並保留原始 `sn` 標籤。Exporter 回應中不含 SN。 |
| `instance` | 工作內唯一的目標別名 | 保留非空的 `instance`，為空時用 `device_name` 補上。 |
| `device_name` | 選用的顯示別名 | 優先將非空的 `device_name` 複製到 `__param_device_name`，否則使用 `instance`。Exporter 用 `device` 標籤回傳該別名。 |

每台設備至少填入一個別名，使用 1–64 個可顯示字元，避開帳號、密碼與 SN。原來只填寫 `instance` 的目標可沿用原設定。兩個別名都為空時，上述規則會省略名稱參數，exporter 預設回傳 `device="river3"`。多台設備共用同一位址時，儀表板無法僅憑位址區分設備。

SN 仍會出現在設定、目標頁面、抓取 URL 和儲存的標籤中。請限制對這些位置與備份的存取。代理日誌應排除請求參數與 `Authorization`。[實測](development/validation.md)中，Prometheus 的 `/api/v1/status/config` 和 vmagent 的 `/config` 會顯示直接填寫的使用者名稱並遮蔽密碼。改用憑據檔後，這些頁面也會隱藏使用者名稱。

若要為某個工作覆寫 exporter 的 API 主機，在該工作的 `basic_auth` 同層加入以下設定。中國區預設已使用此主機。

```yaml
params:
  api_host: ['api-cn.ecoflow.com']
```

另外兩個允許的主機為 `api.ecoflow.com` 和 `api-e.ecoflow.com`，帳號需使用電子郵件地址。切換前請先確認帳號區域。中國大陸以外地區的設備相容性尚未驗證，詳見[支援的設備](devices.zh-TW.md)。

## Exporter 環境變數

**既有部署。** 每道命令都要沿用原本的 Compose 專案名稱與檔案參數。若依靠覆蓋檔啟用 HTTPS，請將命令中的 `docker compose` 替換為 `docker compose -f compose.yaml -f compose.https.yaml`。未設定 `EXPORTER_TLS_ENABLED` 時，單獨使用基礎檔會讓服務切回 HTTP。

參考 [.env.example](../.env.example) 修改設定。執行 `docker compose config --quiet` 檢查後，執行 `docker compose up -d --wait` 使變更生效。採集端的設定需單獨載入。

| 變數 | 預設值 | 用途 |
|---|---|---|
| `EXPORTER_IMAGE` | `ghcr.io/sqkkyzx/ecoflow-exporter:latest` | Compose 映像。快速開始範例固定使用 `ghcr.io/sqkkyzx/ecoflow-exporter:v0.8.0`。 |
| `EXPORTER_BIND_IP` | `127.0.0.1` | 主機發布連接埠的位址。 |
| `EXPORTER_LISTEN` | `0.0.0.0` | 服務監聽位址。Compose 固定了容器內的監聽位址。 |
| `EXPORTER_PORT` | `9098` | TCP 連接埠，1–65535。Compose 在主機與容器內使用相同連接埠。 |
| `EXPORTER_TLS_ENABLED` | `false` | 啟用後所有端點都使用 HTTPS。 |
| `EXPORTER_TLS_SERVER_NAME` | `ecoflow-exporter` | 容器健康檢查驗證的名稱，也是產證工具預設使用的 SAN。 |
| `EXPORTER_TLS_CERT_FILE` | `/run/exporter-tls/tls.crt` | 啟用 HTTPS 時使用的 PEM 憑證鏈。 |
| `EXPORTER_TLS_KEY_FILE` | `/run/exporter-tls/tls.key` | 與憑證相符的未加密私鑰。 |
| `EXPORTER_ALLOW_LEGACY_QUERY` | `false` | 遷移期間暫時允許 URL 憑據。不可與認證標頭混用。 |
| `ECOFLOW_API_HOST` | `api-cn.ecoflow.com` | 預設 EcoFlow API 主機。可在抓取工作中以 `api_host` 覆寫。 |
| `ECOFLOW_STALE_SECONDS` | `120` | 各欄位的最長有效時間，10–3600 秒。 |
| `ECOFLOW_READ_COOLDOWN_SECONDS` | `30` | 每次嘗試補讀後的最短等待時間，5–3600 秒。 |
| `ECOFLOW_RECONNECT_MIN_SECONDS` | `5` | 初始重連等待時間，1–3600 秒，不得超過上限。 |
| `ECOFLOW_RECONNECT_MAX_SECONDS` | `300` | 含隨機抖動的重連等待上限，1–86400 秒。 |
| `ECOFLOW_MQTT_CREDENTIAL_TTL_SECONDS` | `86400` | MQTT 憑據快取時間，0–604800 秒。僅在重連前檢查，`0` 關閉依時間更新。 |
| `ECOFLOW_AUTH_RETRY_SECONDS` | `300` | 認證失敗後的重試等待時間，30–86400 秒。 |
| `ECOFLOW_SESSION_TTL_SECONDS` | `300` | 閒置會話保留時間，30–86400 秒。 |
| `ECOFLOW_MAX_SESSIONS` | `16` | 同時存在的設備會話上限，1–1024。 |
| `LOG_LEVEL` | `INFO` | `DEBUG`、`INFO`、`WARNING` 或 `ERROR`。 |

- `EXPORTER_IMAGE` 與 `EXPORTER_BIND_IP` 僅供 Compose 使用。隨附的 [compose.yaml](../compose.yaml) 固定了 `EXPORTER_LISTEN`，並將 `./secrets/exporter-tls` 掛載到 `/run/exporter-tls`。若要自訂憑證路徑，需將兩個路徑變數傳入 exporter，並將檔案掛載到對應位置。只修改 `.env` 中的路徑不會生效。
- 布林設定支援 `true`、`false`、`1` 和 `0`。基礎 Compose 檔案預設使用 HTTP。未設定開關時，[HTTPS 覆蓋檔](../compose.https.yaml) 預設啟用 HTTPS。明確設為 `false` 時會忽略憑證路徑。未使用 Compose 時，如果沒有設定開關，同時指定兩個檔案路徑即可啟用 TLS。
- 預設情況下，讀數在恰好 120 秒時仍有效。訂閱成功後，核心讀數缺失或過期可能觸發補讀。即使傳送失敗，也要等冷卻時間結束。AC 輸出累計電量缺失或過期不會觸發補讀。

## 重連與 MQTT 憑據

- **網路故障。** Exporter 沿用登入權杖與 MQTT 憑據。重試等待時間依指數增長，加入隨機抖動後仍在設定的上下限內。訂閱穩定 60 秒後，等待時間恢復初始值。
- **憑據使用時間。** 重連前，若距上次取得憑據已達設定時間，exporter 會先更新憑據。正常連線不會因此中斷。預設 24 小時是本機更新策略，伺服器可能提早拒絕憑據。
- **授權失敗。** 即使關閉依時間更新，MQTT 連線遭拒且回傳碼為 134 或 135 時，exporter 仍會使用既有權杖重新取得憑據，更新頻率受 `ECOFLOW_AUTH_RETRY_SECONDS` 限制。若取得憑據時收到 HTTP 401、403 或 API 明確拒絕，exporter 會等待後重新登入。HTTP 429 會保留權杖。

## 共用連線與設備容量

同一 exporter 程序內，API 主機、正規化後的帳號與密碼（含前後空格）均相同的設備共用 App 登入、MQTT 憑據和一條 MQTT 連線。中國區手機號碼有無 `+86` 前綴均可。不同抓取工作也能共用連線。多個 exporter 副本各自登入。

在兩個帳號的範例中，`home-ups` 和 `desk-ups` 共用一條連線，`office-ups` 使用另一條連線。在單一帳號的範例中，三台設備共用一條連線。兩個範例均占用三個設備名額。每個 SN 的訂閱、讀數、補讀冷卻時間、AC 事件歷史與閒置時間分別維護。同一設備改用其他別名抓取時，只有回應中的標籤會改變。

`ECOFLOW_SESSION_TTL_SECONDS` 應明顯長於抓取間隔。停止抓取單台設備後，閒置回收時會取消該設備的訂閱。最後一台設備回收後才關閉共用連線。更換密碼會另行登入，在舊會話過期前，每台受影響的設備都需要一個額外名額。若回收閒置會話後容量仍滿，新目標會收到 HTTP 503 與 `session pool full`。現有設備繼續採集。

抓取 `/metrics` 後，可用 `increase(ecoflow_exporter_sessions_rejected_total[5m]) > 0` 檢查是否因容量不足拒絕過請求，用 `ecoflow_exporter_sessions_evicted_total` 查看閒置會話回收次數。所有會話共用 25 秒的關閉時間，Compose 預留 30 秒。

[指標參考](metrics.zh-TW.md) · [故障排除](troubleshooting.zh-TW.md) · [遷移指南](migration.zh-TW.md)
