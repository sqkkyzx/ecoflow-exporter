# EcoFlow RIVER 3 UPS Exporter

[English](README.md) · [简体中文](README.zh-CN.md) · **繁體中文**

透過 EcoFlow App 的雲端 MQTT 取得電量、AC 接入狀態與功率，在 `9098` 埠提供 Prometheus 格式的指標。適合用 vmagent 或 Prometheus 持續監測，希望手機 App 退出後仍能收到低電量和 AC 狀態告警的使用者。

主要驗證機型是中國區 **睿 RIVER 3 UPS（R655）**。R654 可用相同 schema 試驗，其他機型、區域和韌體尚未驗證。這是非官方的唯讀工具，依賴設備 Wi-Fi、網際網路與 App 私有介面。

```text
RIVER 3 UPS → EcoFlow 雲端 MQTT → exporter :9098/probe ← vmagent → VictoriaMetrics
                                                                  ↓
                                                         vmalert / Grafana
```

**v0.4.0 新增 [AC 輸出累計電量](#ac-輸出累計電量)。** 這項讀數顯示設備供給 AC 負載的電量。從 v0.3.0 升級可沿用現有抓取設定、標籤和告警規則。

**採集診斷。** 若 `/probe` 回 HTTP 200 卻沒有電池電量，先看 [`ecoflow_collection_state`](#採集診斷)。它會指出正在登入、訂閱被拒、等候設備上報，或某個核心欄位已過期。

**短暫 AC 中斷。** 即使每 15 秒抓取一次，前後都顯示已接入，只要期間收到連續有效的 `1 → 0 → 1`，下次抓取就能看見斷開與恢復各一次，以及最近中斷時長。可選用 [8 條告警規則](examples/ALERTS.md) 和 [Grafana 儀表板](examples/GRAFANA.md)。

**觀測限制**　記錄的是設備原生 AC 接入旗標。雲端沒送達的變化無法還原，網路或設備失聯時應另看採集告警。尚需在實機上對照旗標和市電，詳見 [驗證記錄](VALIDATION.md)。

## 1. 選擇 HTTP 或 HTTPS

**自 v0.2.0 起支援 Basic Auth 與原生 HTTPS。** `/probe` 從 `Authorization` 請求標頭接收 EcoFlow 帳密，預設拒絕 URL 帳密。v0.1.1 不支援這個格式。以下兩種方式都使用已發布的 `v0.4.0` 映像，支援 Linux AMD64 和 ARM64。請在含有 [compose.yaml](compose.yaml) 的目錄擇一部署。若要持久化，將 `EXPORTER_IMAGE` 和 `EXPORTER_TLS_ENABLED` 的值寫入 `.env`。

[Compose](compose.yaml) 預設使用 HTTP。在 `.env` 設定 `EXPORTER_TLS_ENABLED=false` 可完全關閉 TLS，設為 `true` 則在同一埠啟用 HTTPS。變更後執行 `docker compose up -d` 重建服務。Exporter 不按來源地址或網段選擇協議。**HTTP 不會加密 Basic Auth 帳密。** 使用 VPN 時，請確認整段抓取路徑均受保護。

### HTTP 部署

在專案根目錄執行。要自訂埠或綁定位址，可在部署目錄的 `.env` 設定，見 [.env.example](.env.example)。此檔案不需要 EcoFlow 帳密和 SN。

```sh
export EXPORTER_IMAGE=ghcr.io/sqkkyzx/ecoflow-exporter:v0.4.0
export EXPORTER_TLS_ENABLED=false
docker compose config --quiet
docker compose up -d --wait
docker compose ps
curl -fsS http://127.0.0.1:9098/healthz
```

| 採集端所在位置 | 宿主機發布埠與抓取地址 |
|---|---|
| 宿主機原生進程 | 預設 `EXPORTER_BIND_IP=127.0.0.1`，抓取 `127.0.0.1:9098` |
| 共用 Docker 網路 | 直接抓取 `ecoflow-exporter:9098`，不需要對外發布埠 |
| 其他主機、LAN 或 VPN | 設 `EXPORTER_BIND_IP` 為宿主機實際擁有的介面 IP，抓取該 IP 或對應的 DNS 名稱。檢查服務時也使用這個地址 |

`EXPORTER_BIND_IP` 只控制 Docker 在宿主機發布埠的地址，無法限制來源。`0.0.0.0` 會在所有 IPv4 介面發布。請自行設定防火牆、VPN ACL 或代理存取規則。容器內的 `EXPORTER_LISTEN` 和宿主機的埠映射分開設定。

### 直連 HTTPS，可用自簽憑證

Exporter 在 `9098` 直接提供 HTTPS，無須反向代理。`/probe`、`/metrics` 和健康檢查共用此設定。採集端自行決定是否驗證伺服器身分，exporter 不讀取或寫入採集端設定。跳過驗證會失去對伺服器身分的確認。

**用 Docker 一行產生自簽憑證。** 若已有 PEM 格式的憑證鏈（伺服器憑證在前）和對應的無密碼私鑰，可直接放到下列位置，跳過產生步驟。

```sh
docker run --rm --network none --user 0:0 -v "$PWD/secrets/exporter-tls:/run/exporter-tls" ghcr.io/sqkkyzx/ecoflow-exporter:v0.4.0 --generate-tls
```

[產生工具](scripts/generate_tls.py) 會建立 `secrets/exporter-tls/tls.crt` 和 `tls.key`，印出 SHA-256 指紋及到期日。預設憑證的 SAN 為 `DNS:ecoflow-exporter`，有效期 365 天，私鑰權限為 `0600`。工具拒絕覆寫，容器重啟不會重新產生憑證。初次產生時可用 `--server-name ups.example.internal` 或 `--server-name 192.0.2.10` 指定一個 DNS 名稱或 IP。

一次性容器用 root 寫入新掛載的目錄，只把新私鑰的擁有者設為 `10001:10001`，完成後退出。正式服務使用 `10001:10001` 並唯讀掛載該目錄。若自行準備檔案或在宿主機執行 `python3 scripts/generate_tls.py`，請確認此身分可進入目錄並讀取憑證與私鑰，避免向其他使用者開放私鑰。

**啟動並驗證。** 以下命令使用預設名稱、地址和埠。若更改 SAN，請同步設定 `EXPORTER_TLS_SERVER_NAME` 供容器健康檢查使用。

```sh
export EXPORTER_IMAGE=ghcr.io/sqkkyzx/ecoflow-exporter:v0.4.0
export EXPORTER_TLS_ENABLED=true
docker compose config --quiet
docker compose up -d --wait
curl -fsS --noproxy '*' --cacert secrets/exporter-tls/tls.crt \
  --resolve ecoflow-exporter:9098:127.0.0.1 https://ecoflow-exporter:9098/healthz
```

`EXPORTER_TLS_ENABLED=true` 預設讀取 `/run/exporter-tls/tls.crt` 和 `/run/exporter-tls/tls.key`。原生 Python 或 `docker run` 可同時指定 `EXPORTER_TLS_CERT_FILE` 與 `EXPORTER_TLS_KEY_FILE` 改用其他路徑。啟用時缺檔、憑證與私鑰不匹配或無法讀取都會停止啟動。`false` 時忽略憑證路徑。未設開關時，直接提供一對路徑仍會啟用 TLS。[舊版覆蓋檔](compose.https.yaml) 保留相容性，未指定開關時預設啟用 TLS。

**相容性**　已驗證 Prometheus 和 vmagent 的原生 HTTP、HTTPS 嚴格驗證及 HTTPS 跳過驗證模式，見 [驗證記錄](VALIDATION.md)。驗證自簽憑證時只需分發公開憑證 `tls.crt`，私鑰 `tls.key` 僅留在 exporter 主機。

**換證**　到期前沿用原有 SAN 產生新憑證和私鑰。使用 Docker 時，將上方掛載的宿主機目錄改為 `$PWD/secrets/exporter-tls-next`，容器內路徑維持 `/run/exporter-tls`。直接執行 Python 時用 `--output-dir secrets/exporter-tls-next`。先將新舊兩張公開憑證合併到採集端的 `ca_file` 並重新載入，再更換伺服器憑證與私鑰、檢查權限並重建 exporter 容器。確認抓取成功後從採集端移除舊憑證並重新載入。若以單檔綁定掛載，換檔後請確認容器內也已讀到新內容。

## 2. 在 vmagent 或 Prometheus 設定設備

**每個帳號一個 job，同帳號的多台設備共用 Basic Auth。** `username` 只填 EcoFlow 帳號，中國區填手機號。`password` 填 App 密碼，可含冒號，不能用簡訊驗證碼替代。兩者可以直接填在 YAML 中，也可從檔案讀取。每台設備的完整 SN 單獨填在 `labels.sn`，`instance` 填方便辨認的別名。

請將 [vmagent.yml](vmagent.yml) 複製到倉庫外的私有設定目錄後再填入真實值。限制設定檔、備份和採集端管理頁的讀取權限。YAML 建議使用單引號包住兩個值，內容中的單引號寫成連續兩個單引號 `''`。

**可見範圍**　SN 會出現在設定、抓取 URL、目標頁和入庫後的指標標籤，代理的存取日誌也可能記錄它。實測明文設定時，Prometheus 的 `/api/v1/status/config` 和 vmagent 的 `/config` 會顯示帳號並遮蔽密碼。使用憑據檔可讓這兩個頁面隱藏帳號，SN 仍可見。

將下列 job 合併到現有 `scrape_configs`，保留原 remote write 設定。範例在共用 Docker 網路使用 HTTP。請按部署情況更改 `targets` 並確認協議與 exporter 一致。

```yaml
scrape_configs:
  - job_name: ecoflow
    scheme: http
    metrics_path: /probe
    follow_redirects: false
    basic_auth:
      username: 'YOUR_CN_PHONE_NUMBER'
      password: 'YOUR_ECOFLOW_APP_PASSWORD'
    static_configs:
      - targets: ['ecoflow-exporter:9098']
        labels:
          sn: 'YOUR_DEVICE_SN'
          instance: home-ups
    relabel_configs:
      - source_labels: [sn]
        target_label: __param_sn
      - source_labels: [instance]
        target_label: __param_device_name
```

如要改用檔案，只需將上面整個 `basic_auth` 區塊替換為下列內容，其他設定不變。

```yaml
basic_auth:
  username_file: /run/secrets/ecoflow/home-ups.username
  password_file: /run/secrets/ecoflow/home-ups.password
```

兩個檔案分別存放單行 UTF-8 的帳號和 App 密碼，不加引號。路徑以採集進程可見的位置為準，無須掛載給 exporter。`username` 和 `username_file` 互斥，`password` 和 `password_file` 也互斥。若密碼首尾包含空白，建議用帶引號的明文設定，避免採集端讀檔時裁掉空白。

- 採集端將 `sn` 複製到 `__param_sn`，將 `instance` 複製到 `__param_device_name`。範例請求為 `/probe?device_name=home-ups&sn=YOUR_DEVICE_SN`。Exporter 以 `device` 回傳別名，採集端保留 `sn` 和 `instance` 標籤。直接讀取 `/probe` 的原始回應不含 SN。
- 同帳號新增設備時，在 `static_configs` 多加一組 `targets` 和 `labels`，分別填入該設備的 `sn` 和 `instance`。不同帳號請分開設定 job。可用 `params.api_host` 覆寫預設中國區主機。
- Basic Auth 在此用來傳遞設備登入資料。Exporter 不配置設備密碼或帳號清單，運行中會在會話記憶體保留登入所需資料，以便重連。HTTP 200 只代表收到可處理的請求，雲端登入結果請看 `ecoflow_login_success`。這個介面不提供獨立的存取控制，請限制來源，代理勿記錄 `Authorization`。
- 請使用 `follow_redirects: false`。版本與會話池統計另用不帶憑據的 job 抓取 `/metrics`。[Prometheus HTTP 配置](https://prometheus.io/docs/prometheus/latest/configuration/configuration/#http_config) · [vmagent 文件](https://docs.victoriametrics.com/victoriametrics/vmagent/)

### 從 v0.1.1 遷移

1. 將 `account` 和 `password` 從設備標籤移到 job 的 `basic_auth`，刪除 `__param_account` 與 `__param_password` 規則。保留 `sn` 到 `__param_sn` 的複製規則，從舊 `labeldrop` 移除 `sn`。移除以 SN 覆寫 `instance` 的舊規則，按上例改用 `instance` 保存別名，依賴序號的儀表板和告警改用 `sn`。跨機部署須顯式指定可達的宿主機地址。
2. 可同時切換兩端，或暫時設 `EXPORTER_ALLOW_LEGACY_QUERY=true` 先升級 exporter。請先更新 `compose.yaml` 或直接將此設定傳給容器，舊版 Compose 檔不會傳入 `.env` 中的新開關。此開關僅允許舊的 URL 憑據，與 HTTP／HTTPS 選擇無關。舊 URL 仍可能出現在目標頁或日誌中。
3. 重新載入採集配置。在目標頁確認 URL 帶有 `sn`，且不含帳號和密碼。檢查 `up` 與 `probe_success` 後關閉相容開關並重建 exporter 容器。既有的歷史標籤與存取日誌不會自動清除。

## 3. 確認資料和告警

首次抓取可能已經 HTTP 200，但 MQTT 登入或訂閱還在進行。等幾輪抓取後，在 VictoriaMetrics 或 Prometheus 按設備檢查以下查詢。

| 查詢 | 判讀 |
|---|---|
| `up{job="ecoflow"}` | 1 表示抓取成功。0 表示抓取失敗，先查網路、埠與參數 |
| `probe_success{job="ecoflow"}` | 1 表示已連線和訂閱，並有新鮮、有效的電量和 AC 旗標 |
| `ecoflow_battery_soc_percent{job="ecoflow",sn="YOUR_DEVICE_SN"}` | 按完整 SN 查詢一台設備的電量 |
| `ecoflow_battery_soc_percent{job="ecoflow"} < 30` | 電量低於 30%，範例在低於 10% 時提升告警等級 |
| `ecoflow_ac_connected{job="ecoflow"} == 0` | 設備原生 AC 接入旗標為 0。正式告警前以實機對照旗標與市電狀態 |
| `increase(ecoflow_ac_outages_total{job="ecoflow"}[2m]) > 0` | 最近兩分鐘有觀測到 AC 斷開，需有足夠的抓取樣本 |
| `ecoflow_metric_available{job="ecoflow",metric="ac_connected"} == 0` | AC 資料未知或已過期，應獨立告警 |
| `absent_over_time(up{job="ecoflow",instance="home-ups"}[5m])` | 指定目標已有 5 分鐘沒有抓取狀態。依實際別名替換 `home-ups` |

### 可選告警與儀表板

- [告警規則](examples/vmalert.yml) 包含 AC 未接入、短暫中斷、兩級低電量、MQTT 失聯、資料缺失或過期、抓取失敗及目標消失。預設抓取和評估間隔為 15 秒。先按 [告警說明](examples/ALERTS.md) 核對設備別名，目標消失規則預設檢查 `home-ups`。
- [Grafana 儀表板](examples/grafana.json) 可按設備查看電池電量、功率、AC 輸出累計電量、AC 事件及採集狀態。見 [匯入說明](examples/GRAFANA.md)。
- 兩份示例均獨立於 exporter。部署 exporter 不會安裝規則、改動儀表板或推送通知。

### AC 事件的計算方式

| 指標 | 何時更新 |
|---|---|
| `ecoflow_ac_outages_total` | 有效旗標從 1 變為 0 時累加 |
| `ecoflow_ac_restores_total` | 有效旗標從 0 變為 1 時累加 |
| `ecoflow_ac_last_outage_timestamp_seconds` | 最近斷開的本機接收時間，Unix 秒 |
| `ecoflow_ac_last_restore_timestamp_seconds` | 最近恢復的本機接收時間，Unix 秒 |
| `ecoflow_ac_last_outage_duration_seconds` | 最近一次中斷從斷開到恢復的經過秒數，僅在可完整配對時提供 |

首次有效讀數只建立基準。啟動時若已斷開，`ecoflow_ac_connected` 仍為 0，恢復時可計一次恢復，但因缺少起點而不輸出時長。重複旗標可維持連續性，快取、回覆及其他欄位不會延長 AC 旗標的有效期。

失聯、無效旗標、前一筆 AC 讀數過期或時鐘回撥造成時間倒序時，下一個有效讀數重新建立基準。新的斷開會清除上一次時長。時長按單調時鐘計算，避免以兩個不相干的時間戳推算。

計數與最近事件保存在各設備會話的記憶體中。MQTT 重連保留歷史，會話閒置回收、憑據變更建立新會話或進程重啟後從零開始。多次中斷都會累加，時間和時長只保留最近值。若在下次抓取前重啟，未抓取的事件可能遺失。

### HTTP 端點

| 路徑 | 用途 |
|---|---|
| `/probe` | 單台設備的讀數與診斷。缺少或無法解析 Basic 標頭回 401。參數錯誤、混用憑據或未啟用的 URL 憑據回 400，滿載時的新目標、服務停止中或會話啟動失敗回 503。雲端登入失敗仍可能回 200，請查 `probe_success` |
| `/metrics` | 版本與會話池統計，包括 `ecoflow_exporter_build_info`、`ecoflow_exporter_sessions` 和建立、復用、回收、拒絕計數。無須設備帳密，不會觸發登入 |
| `/healthz` | 服務存活檢查，供 Docker 使用 |
| `/readyz` | 至少一台設備有有效 SOC 和 AC 旗標時回 200，否則回 503。多台設備應各自查 `probe_success` |

### 採集診斷

`/probe` 每次只輸出一個 `ecoflow_collection_state{state="…"} 1`。可用 `ecoflow_collection_state{state!="ready"} == 1` 找出尚未就緒的設備，再查看 `state`。

| `state` | 如何判讀 |
|---|---|
| `starting`、`login`、`certification`、`connecting`、`subscribing` | 正在啟動、登入 App、取得 MQTT 憑據、連線或等待訂閱確認。首次抓取時可能短暫出現 |
| `login_failed`、`certification_failed` | App 登入或取得 MQTT 憑據失敗。日誌區分 DNS、TLS、逾時、HTTP 狀態和 API 拒絕 |
| `connect_failed`、`connect_timeout`、`connect_rejected` | 連線失敗、連線逾時或 broker 明確拒絕。拒絕時查看 `operation="connect"` 的返回碼 |
| `subscription_failed`、`subscription_timeout`、`subscription_rejected` | 連線後未完成訂閱就斷線、等待確認逾時，或收到訂閱拒絕。檢查區域、設備歸屬與 SN，不能單憑訂閱拒絕認定密碼錯誤 |
| `waiting_data`、`no_data` | 本次訂閱後未收到可解碼的即時欄位。超過 `ECOFLOW_STALE_SECONDS` 後從等候轉為無資料，無法據此確認設備已離線 |
| `incomplete_data`、`stale_data` | 收到資料但電量或 AC 旗標缺失、無效，或至少一項已過期。按 `ecoflow_metric_available` 和 `ecoflow_metric_age_seconds` 查具體欄位 |
| `disconnected`、`internal_error` | 訂閱成功後失去連線，或採集執行緒遇到內部錯誤 |
| `ready` | 電量和 AC 旗標同時可用，對應 `probe_success=1`。AC 旗標為 0 也可能就緒 |

**歷史診斷**　以下指標跟隨設備會話。重連後保留，會話回收或程序重啟後重置。抓取只讀取快照，不增加失敗次數或刷新時間。

| `/probe` 指標 | 意義 |
|---|---|
| `ecoflow_last_success_timestamp_seconds` | 最近一次有效的電量或 AC 更新且兩項同時新鮮的本機接收時間。從未成功時省略。僅更新功率或累計電量、收到快取或補讀回覆都不會推進時間 |
| `ecoflow_consecutive_failures` | 背景登入、憑據取得、連線、訂閱或斷線失敗的連續次數。核心資料恢復時歸零。資料過期本身不增加計數 |
| `ecoflow_last_failure_timestamp_seconds{reason="…"}` | 最近一次背景失敗的時間與原因。重試進行中或恢復後仍可查閱 |
| `ecoflow_mqtt_last_rejection_code{operation="…"}` | 最近一次拒絕的 MQTT 返回碼。`connect` 為連線，`property` 為即時上報訂閱，`get_reply` 為補讀回覆訂閱。只列被拒項目，無可用返回碼時省略 |
| `ecoflow_mqtt_reconnects_by_reason_total{reason="…"}` | 依上一次 MQTT 會話的結束原因統計實際重連嘗試，合計等於原有 `ecoflow_mqtt_reconnects_total`。首次連線不計 |

例如 `state="subscription_rejected"` 且 `operation="get_reply"` 的返回碼為 128，表示補讀回覆訂閱遭拒。若目前已是 `ready`，保留的拒絕碼只代表過去的事件。日誌不列出帶 SN 的 topic。

**執行版本**　`/metrics` 的 `ecoflow_exporter_build_info` 提供 `version`、`revision` 和 `python_version`。發布流程在建置時注入提交的完整 SHA。原始碼直接啟動或未指定 `VCS_REF` 的本機映像會顯示 `revision="unknown"`。從乾淨的 Git 工作目錄建置時，可執行 `docker build --build-arg VCS_REF="$(git rev-parse HEAD)" -t ecoflow-exporter:local .`。

### 資料更新與指標

`device` 標籤來自 `device_name`，預設是 `river3`。每個欄位按本地接收時間獨立計算年齡，與設備實際採樣時間可能不同。失聯、過期或從未收到時會省略對應的物理數值，合法的 0 仍會輸出。**不能用 AC 輸入 0 W 推斷停電。**

| 指標 | 意義 |
|---|---|
| `ecoflow_battery_soc_percent`、`ecoflow_ac_connected` | 電量百分比、原生 AC 接入旗標（1 接入，0 未接入） |
| `ecoflow_ac_input_power_watts`、`ecoflow_ac_output_power_watts` | AC 輸入、輸出功率，輸出取絕對值 |
| `ecoflow_ac_output_energy_wh` | 設備上報的 AC 輸出累計電量，單位為瓦時（Wh） |
| `ecoflow_total_input_power_watts`、`ecoflow_total_output_power_watts`、`ecoflow_solar_input_power_watts` | 總輸入、總輸出及太陽能輸入功率 |
| `ecoflow_metric_available`、`ecoflow_metric_age_seconds`、`ecoflow_metric_last_received_timestamp_seconds` | 以 `metric` 標籤區分各欄位的可用性、年齡和上次接收時間 |
| `ecoflow_login_success`、`ecoflow_mqtt_connected`、`ecoflow_mqtt_subscribed` | 依序定位登入、MQTT 連線和訂閱階段 |
| `ecoflow_telemetry_available`、`ecoflow_last_live_received_timestamp_seconds` | 是否至少一項可用、上次收到可解碼的非快取資料時間 |
| `ecoflow_read_requests_total` | 按 `reason="no_data"` 或 `reason="stale_data"` 統計補讀嘗試 |
| `ecoflow_cached_messages_total`、`ecoflow_decode_errors_total` | 快取或回覆訊息數、解碼錯誤數 |

訂閱成功後，若電量缺失或超出 0–100%，且沒有其他有效電量來源，或 AC 旗標缺失或不為 0／1，會按 `no_data` 補讀。電量、AC 旗標或曾收到的 AC 輸入／輸出功率超過新鮮度門檻時，按 `stale_data` 補讀。同組內有有效且新鮮的讀數就不用補讀。預設接收滿 120 秒仍有效，超過才過期。

補讀只發送唯讀 Protobuf GET。嘗試後預設至少等待 30 秒，資料正常時不固定輪詢。retained 訊息、雲端快照和 `get_reply` 不會刷新即時資料。斷線後清除舊會話讀數並重連，授權失敗時限速重試。

### AC 輸出累計電量

Exporter 只讀取[顯示統計清單](vendor/ef_river3.proto)中明確帶有數值的 `STATISTICS_OBJECT_AC_OUT_ENERGY`（類型 2）。[兩台 R655 實測](VALIDATION.md)顯示，每增加 1 約為 1 Wh。累計起點與重置條件尚未確認，因此使用 Gauge，讀數回落時原樣顯示。這個值表示 AC 端供給負載的累計電量，不能直接當作所選時段用電量、市電輸入電量或 UPS 自身損耗。

使用即時查詢將最新讀數換算為度（kWh），另可單獨檢查可用性。

```promql
ecoflow_ac_output_energy_wh{job="ecoflow"} / 1000
```

```promql
ecoflow_metric_available{job="ecoflow",metric="ac_output_energy_wh"}
```

這個欄位獨立計算新鮮度。缺失或過期不會觸發補讀，也不影響 `probe_success`。如果自訂告警匹配了所有 `ecoflow_metric_available` 時間序列，請限定需要監測的欄位。

### 全域設定

| 環境變數 | 預設值 | 用途 |
|---|---|---|
| `ECOFLOW_API_HOST` | `api-cn.ecoflow.com` | 可由目標的 `api_host` 覆寫 |
| `EXPORTER_IMAGE` | `ghcr.io/sqkkyzx/ecoflow-exporter:latest` | Compose 使用的映像，測試開發版請設定為自建映像 |
| `EXPORTER_BIND_IP` | `127.0.0.1` | 宿主機發布埠的綁定地址，與 HTTP／HTTPS 無關 |
| `EXPORTER_ALLOW_LEGACY_QUERY` | `false` | 暫時接受舊版 URL 憑據，不能與認證標頭混用 |
| `EXPORTER_TLS_ENABLED` | `false` | `true` 提供 HTTPS，`false` 使用純 HTTP。亦接受 `1` 與 `0` |
| `EXPORTER_TLS_CERT_FILE`、`EXPORTER_TLS_KEY_FILE` | `/run/exporter-tls/tls.crt`、`/run/exporter-tls/tls.key` | 啟用 TLS 時使用，可成對指定其他路徑 |
| `EXPORTER_TLS_SERVER_NAME` | `ecoflow-exporter` | 自簽時預設的 SAN 和 exporter 健康檢查驗證的名稱 |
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

在 Mac 雙擊 [start.command](probe/ecoflow-wifi-cloud-probe/start.command)。選 1 純訂閱，選 6 測試關閉 App 後的按需讀取，選 5 查看最近一次本地結果。手動輸入的密碼會顯示在終端。手機號和 SN 存在 `config/profile.json`（`0600`），密碼由 macOS 鑰匙圈管理。探測結果存於本機 `.agents/probe/results/`。

v0.1.1 已在 Mac 原生 Python 上透過 `/probe` 取得中國區 RIVER 3 UPS 的即時電量與 AC 旗標。150 秒內抓取 15 次，只登入一次。另一輪曾在第 90 秒仍缺 AC 旗標，第 120 秒已就緒，之後觀察到旗標過期、補讀和恢復。請為啟動留出時間，另看 [驗證記錄](VALIDATION.md) 確認測試邊界。

- [驗證記錄](VALIDATION.md) · [測試方法](docs/TESTING.md) · [Mac 探測說明](probe/ecoflow-wifi-cloud-probe/README.md)
- [採集設計](docs/FINAL_SOLUTION.md) · [檔案索引](docs/SOURCE_MAP.md) · [開發指南](AGENTS.md) · [待辦清單](TODO.md)
- [Apache-2.0 授權](LICENSE) · [協議來源與聲明](NOTICE) · [第三方授權](vendor/LICENSE)
