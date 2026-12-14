# 部署 EcoFlow Exporter

[English](deployment.md) · [简体中文](deployment.zh-CN.md) · **繁體中文** · [返回首頁](../README.zh-TW.md)

準備 Docker 與 Compose v2，使用已發布的 Linux AMD64 或 ARM64 映像。在 [compose.yaml](../compose.yaml) 所在目錄執行命令。選擇下文的一種協定，將對應設定寫入同一目錄的 `.env`。EcoFlow 帳號、密碼與設備序號只需在採集端設定。Shell 中已匯出的變數優先於 `.env`。

**既有部署。** 每道命令都要沿用原本的 Compose 專案名稱與檔案參數。若依靠覆蓋檔啟用 HTTPS，請將命令中的 `docker compose` 替換為 `docker compose -f compose.yaml -f compose.https.yaml`。未設定 `EXPORTER_TLS_ENABLED` 時，單獨使用基礎檔會讓服務切回 HTTP。

## 選擇採集端可連線的位址

| vmagent 或 Prometheus 的執行位置 | Docker 連接埠發布方式 | 抓取目標 |
|---|---|---|
| 直接在 Docker 主機執行 | 保留 `EXPORTER_BIND_IP=127.0.0.1` | `127.0.0.1:9098` |
| 同一 Docker 網路中的容器 | 只有該網路需要存取時可省略 `ports` | `ecoflow-exporter:9098` |
| 區域網路或 VPN 上的另一台主機 | 將 `EXPORTER_BIND_IP` 設為 Docker 主機的區域網路或 VPN 位址 | 該位址或對應的 DNS 名稱，加上連接埠 `9098` |

採集端容器內的 `127.0.0.1` 指向容器本身。Exporter 在**容器內**維持監聽 `0.0.0.0`。在主機上，`EXPORTER_BIND_IP=0.0.0.0` 會將連接埠發布到所有 IPv4 介面。請透過防火牆、VPN 存取控制或代理限制連線。Basic Auth 用來傳送設備帳密，無法限制誰能連線至服務。

下文採用第一種方式。如果變更網路或連接埠，兩個抓取工作與健康檢查命令中的連線位址也要一併調整。所有端點共用一種協定，服務不會依用戶端網段切換協定。

## 同一台主機使用 HTTP

**HTTP 會以未加密的方式傳送 Basic Auth 帳密。** 請使用回環位址或全程受保護的可信連線。跨主機抓取時建議使用 HTTPS。

```dotenv
EXPORTER_IMAGE=ghcr.io/sqkkyzx/ecoflow-exporter:v0.5.0
EXPORTER_BIND_IP=127.0.0.1
EXPORTER_PORT=9098
EXPORTER_TLS_ENABLED=false
```

```sh
docker compose config --quiet
docker compose up -d --wait
docker compose ps
curl -fsS --noproxy '*' http://127.0.0.1:9098/healthz
```

看到 `ok` 後，依照[抓取設定](configuration.zh-TW.md)新增 HTTP 工作。

## 使用自簽憑證啟用 HTTPS

### 首次產生憑證

使用空目錄 `secrets/exporter-tls`。Docker 可以在掛載時建立這個目錄。臨時容器需要寫入權限。

```sh
docker run --rm --network none --user 0:0 \
  -v "$PWD/secrets/exporter-tls:/run/exporter-tls" \
  ghcr.io/sqkkyzx/ecoflow-exporter:v0.5.0 \
  --generate-tls --server-name ecoflow-exporter
```

命令會輸出 SHA-256 指紋與到期時間，並產生有效期 365 天的憑證 `tls.crt` 與私鑰 `tls.key`。已有同名檔案時會拒絕覆寫。憑證的主體別名（SAN）為 `DNS:ecoflow-exporter`。若要更換名稱，可指定一個 DNS 名稱或 IP，例如 `--server-name ups.example.internal` 或 `--server-name 192.0.2.10`。容器健康檢查與兩個抓取工作都要驗證該 SAN。僅有一般名稱（CN）的憑證無法通過驗證。

產生憑證的容器以 root 執行，將新私鑰的擁有者與群組設為 `10001:10001`，權限設為 `0600`。服務以 `10001:10001` 執行，以唯讀方式掛載憑證目錄。請確保該使用者能進入目錄並讀取這兩個檔案。私鑰只保留在 exporter 主機上。

### 啟用 HTTPS 並驗證憑證名稱

```dotenv
EXPORTER_IMAGE=ghcr.io/sqkkyzx/ecoflow-exporter:v0.5.0
EXPORTER_BIND_IP=127.0.0.1
EXPORTER_PORT=9098
EXPORTER_TLS_ENABLED=true
EXPORTER_TLS_SERVER_NAME=ecoflow-exporter
```

```sh
docker compose config --quiet
docker compose up -d --wait
docker compose ps
curl -fsS --noproxy '*' --cacert secrets/exporter-tls/tls.crt \
  --resolve ecoflow-exporter:9098:127.0.0.1 https://ecoflow-exporter:9098/healthz
```

curl 連線至回環位址，驗證的名稱為 `ecoflow-exporter`。如果 SAN 使用其他 DNS 名稱，請同時修改 `--resolve` 與 URL 中的名稱。如果 SAN 使用 IP，直接連線至該 IP 並移除 `--resolve`。

### 設定採集端

在同一台主機上，只將**公開憑證**複製到採集端可讀取的位置。採集端位於遠端主機或容器時，核對指紋，將公開憑證複製或掛載到採集程序可見的路徑。

```sh
sudo install -d -m 0755 /etc/ecoflow-exporter
sudo install -m 0644 secrets/exporter-tls/tls.crt /etc/ecoflow-exporter/ca.crt
```

在私有設定檔中替換下方三個佔位符。如果已有 `scrape_configs`，將兩個工作合併進去，保留原來的全域設定及遠端寫入設定。憑據檔和多帳號範例見[抓取設定](configuration.zh-TW.md)。

```yaml
scrape_configs:
  - job_name: ecoflow
    scrape_interval: 15s
    scrape_timeout: 5s
    scheme: https
    metrics_path: /probe
    follow_redirects: false
    tls_config:
      ca_file: /etc/ecoflow-exporter/ca.crt
      server_name: ecoflow-exporter
    basic_auth:
      username: 'YOUR_CN_PHONE_NUMBER'
      password: 'YOUR_ECOFLOW_APP_PASSWORD'
    static_configs:
      - targets: ['127.0.0.1:9098']
        labels:
          sn: 'YOUR_DEVICE_SN'
          instance: home-ups
    relabel_configs:
      - source_labels: [sn]
        target_label: __param_sn
      - source_labels: [instance]
        target_label: __param_device_name

  - job_name: ecoflow-exporter
    scrape_interval: 15s
    scrape_timeout: 5s
    scheme: https
    metrics_path: /metrics
    follow_redirects: false
    tls_config:
      ca_file: /etc/ecoflow-exporter/ca.crt
      server_name: ecoflow-exporter
    static_configs:
      - targets: ['127.0.0.1:9098']
```

檢查並重新載入採集設定。先查看 `up{job="ecoflow-exporter"}` 和 `up{job="ecoflow"}`，再等 `probe_success{job="ecoflow"}` 變為 1。前兩項表示 HTTP 請求成功，最後一項表示對應設備的電池電量與 AC 狀態均有效且未過期。

## 使用受信任 CA 簽發的憑證

略過產生憑證的步驟。將 PEM 憑證鏈放在 `secrets/exporter-tls/tls.crt`，伺服器憑證排在最前面。將相符的未加密私鑰放在 `secrets/exporter-tls/tls.key`。依前文檢查權限，將 `EXPORTER_TLS_SERVER_NAME` 與兩處 `server_name` 設為憑證 SAN 中的名稱或 IP。

若用戶端系統已信任簽發機構，省略 `--cacert` 和兩處 `ca_file`。使用私有 CA 時，讓這些選項指向各用戶端的 CA 信任憑證包。保持憑證驗證開啟。

## 輪替憑證

1. 在新目錄中準備相同 SAN 的新憑證。產生自簽憑證時，只將產生命令的主機掛載路徑改為 `$PWD/secrets/exporter-tls-next`，容器內仍使用 `/run/exporter-tls`。
2. 使用自簽憑證時，先將新舊兩張公開憑證放入採集端的 PEM 信任憑證包，重新載入採集設定。更換 CA 時，同樣先讓採集端信任新舊兩條 CA 鏈。
3. 將新憑證和私鑰安裝至服務掛載的目錄，檢查擁有者與權限，再執行 `docker compose up -d --force-recreate --wait ecoflow-exporter`。請沿用啟動 HTTPS 服務時的 Compose 參數。驗證新憑證並檢查兩個抓取工作。單檔綁定掛載可能仍指向替換前的舊檔案。
4. 確認抓取成功後，從信任憑證包中移除舊憑證，再次載入採集設定。

## 啟動或抓取失敗時

- 無法載入私鑰時，檢查路徑、憑證與私鑰是否相符，以及目錄權限。容器未通過健康檢查時，核對 SAN 與 `EXPORTER_TLS_SERVER_NAME`。
- 容器通過健康檢查卻無法抓取時，在採集端檢查 `scheme`、`targets`、`server_name` 及 `ca_file` 的讀取權限。請保持憑證驗證開啟。
- `/healthz` 用來確認程序執行狀態。在至少一台設備上報有效且未過期的電量和 AC 狀態前，`/readyz` 可能回傳 503。單獨抓取 `/metrics` 不會啟動設備會話。

[故障排除](troubleshooting.zh-TW.md) · [指標參考](metrics.zh-TW.md) · [遷移指南](migration.zh-TW.md)
