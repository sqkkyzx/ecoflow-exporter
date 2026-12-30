# EcoFlow RIVER 3 UPS Exporter

[English](README.md) · [简体中文](README.zh-CN.md) · **繁體中文**

[![Release](https://img.shields.io/github/v/release/sqkkyzx/ecoflow-exporter)](https://github.com/sqkkyzx/ecoflow-exporter/releases)
[![Build](https://github.com/sqkkyzx/ecoflow-exporter/actions/workflows/publish-container.yml/badge.svg?branch=main)](https://github.com/sqkkyzx/ecoflow-exporter/actions/workflows/publish-container.yml)
[![GHCR](https://img.shields.io/badge/ghcr.io-amd64%20%7C%20arm64-2496ed)](https://github.com/sqkkyzx/ecoflow-exporter/pkgs/container/ecoflow-exporter)
[![Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE)

用 Prometheus 或 vmagent 監測 EcoFlow 的**電池電量、AC 接入狀態、功率與累計輸出電量**。Exporter 獨立於手機 App 連線到 EcoFlow 雲端。只要連續收到有效的斷開與恢復訊號，就能記錄兩次抓取之間的短暫中斷及其時長。

[快速開始](#快速開始) · [支援的設備](docs/devices.zh-TW.md) · [指標參考](docs/metrics.zh-TW.md) · [故障排查](docs/troubleshooting.zh-TW.md)

[![Grafana 模擬資料範例，AC 中斷 18 分鐘，採集維持正常](docs/assets/grafana-overview.png)](docs/assets/grafana.png)

*Grafana 模擬資料範例。AC 斷開了 18 分鐘，期間 MQTT 和 HTTP 抓取都正常。[查看 v0.5.0 儀表板](docs/assets/grafana.png)*

## 我的設備能用嗎？

| 設備 | v0.8.0 支援情況 |
|---|---|
| 中國區睿 RIVER 3 UPS（`R655`）與睿 RIVER 3（`R651`） | [實機測試](docs/development/validation.md)已讀到電池電量、原生 AC 接入旗標、功率與 AC 輸出累計電量 |
| RIVER 3（`R654`） | 可試用，尚未實機驗證 |
| RIVER 3 Plus（`R631`）、DELTA 2（`R331`）、RIVER 2 Pro（`R62`） | 僅識別型號，不提供即時讀數或按需補讀 |
| 其他 SN 前綴 | 不提供即時讀數，詳見[相容性說明](docs/devices.zh-TW.md) |

**v0.8.0** 在 v0.7.0 原有 8 項讀數的基礎上[新增 50 項選用讀數](docs/metrics.zh-TW.md)，包括電池循環次數（`ecoflow_battery_cycles`）、電流與電芯壓差。6 分鐘實測中，兩台 R655 各上報了 55 種讀數，一台 R651 上報了 58 種。單次抓取的讀數可能更少。

**從 v0.4.0 升級前**，請先依[遷移指南](docs/migration.zh-TW.md)核對 SN 前綴。其他地區與韌體尚未驗證。

這是非官方的唯讀工具。設備需要透過 Wi-Fi 連線到 EcoFlow 雲端，採集依賴 App 的私有介面。無須申請開發者金鑰。部署前請先確認能在 App 中看到設備在線，部署後再驗證退出 App 時設備能否持續回報。

## 快速開始

用 Docker Compose v2 啟動 exporter，假設 Prometheus 或 vmagent 已直接在 Docker 主機上執行。使用 vmagent 時需已有可查詢的遠端儲存服務。**HTTP 會以明文傳輸 Basic Auth 憑據**，這裡僅將連接埠綁定在本機回環位址。採集端在容器或另一台主機上時，請先看[容器網路與 HTTPS 部署](docs/deployment.zh-TW.md)。

### 1. 啟動 exporter

在新建的空目錄中執行以下命令，下載 v0.8.0 的 Compose 檔案並固定映像版本。Exporter 的 `.env` 無須填寫設備帳號、密碼或序號。測試原始碼時可[在本機建置](CONTRIBUTING.md#test-a-local-build)。

```sh
curl -fsSLo compose.yaml https://raw.githubusercontent.com/sqkkyzx/ecoflow-exporter/v0.8.0/compose.yaml
cat > .env <<'EOF'
EXPORTER_IMAGE=ghcr.io/sqkkyzx/ecoflow-exporter:v0.8.0
EXPORTER_BIND_IP=127.0.0.1
EXPORTER_PORT=9098
EXPORTER_TLS_ENABLED=false
EOF
docker compose config --quiet
docker compose up -d --wait
curl -fsS --noproxy '*' http://127.0.0.1:9098/healthz
```

收到 `ok` 表示服務已啟動。首次抓取 `/probe` 時，exporter 才會登入雲端。同一程序內，API 主機、帳號和密碼均相同的設備共用一次登入和一條 MQTT 連線。訂閱、讀數與 AC 事件歷史依設備分別維護。

### 2. 新增一台設備

將以下範例合併到採集端的私有設定檔，三個佔位符分別填入**中國區手機號碼、App 密碼和完整設備 SN**。簡訊驗證碼無法代替密碼。已有 `scrape_configs` 時只需加入以下 job，保留原有設定。

```yaml
scrape_configs:
  - job_name: ecoflow
    scrape_interval: 15s
    scrape_timeout: 5s
    scheme: http
    metrics_path: /probe
    follow_redirects: false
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
```

儲存並重新載入採集設定。每台設備使用唯一的 `instance` 別名。SN 會出現在抓取網址、目標頁面與指標標籤中，需限制存取。請勿提交填有真實資訊的設定檔。[憑據檔、多設備和多帳號範例](docs/configuration.zh-TW.md)

### 3. 確認已讀到設備資料

首次登入、訂閱與等待設備回報可能需要幾分鐘。在 Prometheus 或 VictoriaMetrics 中依序查詢。

| 查詢 | 預期結果 |
|---|---|
| `up{job="ecoflow",instance="home-ups"}` | `1` 表示抓取成功 |
| `ecoflow_device_info{job="ecoflow",instance="home-ups"}` | 查看型號與識別依據，登入前也可能出現 |
| `probe_success{job="ecoflow",instance="home-ups"}` | `1` 表示已收到電池電量與 AC 狀態，且兩者均未過期 |
| `ecoflow_battery_soc_percent{job="ecoflow",instance="home-ups"}` | 電池剩餘百分比，`0` 也是有效值 |
| `ecoflow_ac_connected{job="ecoflow",instance="home-ups"}` | `1` 表示 AC 已接入，`0` 表示未接入，缺值表示未知 |

**抓取成功卻沒有電量？** 查詢 `ecoflow_collection_state{job="ecoflow",instance="home-ups"}`，依照 `state` [排查登入、訂閱或資料過期問題](docs/troubleshooting.zh-TW.md)。

`/probe` 提供單台設備的資料。`/metrics` 提供版本與會話池統計。`/healthz` 檢查服務是否存活，`/readyz` 在至少一台設備就緒時回傳 200。多台設備請分別檢查 `probe_success`。

## 如何看功率和電量？

- **功率（W）** 用 `ecoflow_ac_input_power_watts` 和 `ecoflow_ac_output_power_watts` 查看目前的輸入與輸出。
- **電量（kWh，度）** 用即時查詢 `ecoflow_ac_output_energy_wh{job="ecoflow",instance="home-ups"} / 1000` 查看設備最近回報的 AC 輸出累計電量。累計起點和重置條件尚未確認，讀數可能回落。不能直接用它計算今日用電、市電費用或 UPS 損耗。

AC 狀態取自設備的接入旗標。單憑 `0 W`、資料缺失或 MQTT 斷線無法判斷停電。雲端未送達的變化也無法還原。啟用告警前，請核對實機旗標與市電狀態的對應關係。

## 儀表板和告警

- 在 Grafana 匯入 [v0.8.0 儀表板 JSON](https://raw.githubusercontent.com/sqkkyzx/ecoflow-exporter/v0.8.0/examples/grafana.json)，選擇存有上述指標的 Prometheus 相容資料來源，再選擇 `ecoflow` 和 `home-ups`。[匯入說明](examples/GRAFANA.md)
- [8 條告警規則](examples/ALERTS.md)涵蓋 AC 中斷、低電量和採集異常。請依實際設備別名調整[規則檔](examples/vmalert.yml)，再設定通知管道。

兩項均可選。Exporter 不會自動安裝儀表板、載入規則或傳送通知。

## 更多文件

| 我想了解 | 入口 |
|---|---|
| 部署和維護 | [網路與 HTTPS](docs/deployment.zh-TW.md) · [抓取與環境變數](docs/configuration.zh-TW.md) · [升級遷移](docs/migration.zh-TW.md) |
| 設備和資料 | [相容性與型號識別](docs/devices.zh-TW.md) · [指標與查詢](docs/metrics.zh-TW.md) · [故障排查](docs/troubleshooting.zh-TW.md) |
| 本機驗證 | [選用的 Mac 探測工具](probe/ecoflow-wifi-cloud-probe/README.md) |

[更新記錄](CHANGELOG.md) · [參與開發](CONTRIBUTING.md) · [授權](LICENSE) · [第三方聲明](NOTICE) · [協議授權](vendor/LICENSE)
