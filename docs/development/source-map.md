# 原始碼與資料索引

從倉庫根目錄執行 [exporter.py](../../exporter.py)。執行模組集中在 [ecoflow_exporter/](../../ecoflow_exporter/)，Exporter 離線測試在 [tests/](../../tests/)。Mac 工具及其測試同在 [probe/ecoflow-wifi-cloud-probe/](../../probe/ecoflow-wifi-cloud-probe/)。

先看[採集架構](architecture.md)了解會話和快照。變更欄位、型號或補讀條件時，請對照[協議](protocol.md)及[測試指南](testing.md)。

## 執行路徑

| 內容 | 路徑 |
|---|---|
| 啟動與版本 | [exporter.py](../../exporter.py)、[ecoflow_exporter/build_info.py](../../ecoflow_exporter/build_info.py) |
| 設定與 HTTP／TLS | [ecoflow_exporter/config.py](../../ecoflow_exporter/config.py)、[ecoflow_exporter/web.py](../../ecoflow_exporter/web.py) |
| 會話池與設備採集 | [ecoflow_exporter/sessions.py](../../ecoflow_exporter/sessions.py)、[ecoflow_exporter/collector.py](../../ecoflow_exporter/collector.py) |
| 帳號登入、憑據與重試 | [ecoflow_exporter/account.py](../../ecoflow_exporter/account.py)、[ecoflow_exporter/cloud.py](../../ecoflow_exporter/cloud.py) |
| MQTT 連線、訂閱與訊息分派 | [ecoflow_exporter/mqtt_session.py](../../ecoflow_exporter/mqtt_session.py) |
| 即時資料與診斷指標 | [ecoflow_exporter/metrics.py](../../ecoflow_exporter/metrics.py) |
| 按命令擷取選用欄位與換算單位 | [ecoflow_exporter/measurements.py](../../ecoflow_exporter/measurements.py)、[協議回放](../../tests/test_extra_readings.py) |
| 型號對照、識別依據與解碼器選擇 | [ecoflow_exporter/device_models.py](../../ecoflow_exporter/device_models.py)、[ecoflow_exporter/protocol.py](../../ecoflow_exporter/protocol.py)、[識別測試](../../tests/test_device_models.py) |
| 共用協議、補讀與 Mac 入口 | [ecoflow_exporter/protocol.py](../../ecoflow_exporter/protocol.py)、[ecoflow_exporter/recovery.py](../../ecoflow_exporter/recovery.py)、[Mac 工具的 shared.py](../../probe/ecoflow-wifi-cloud-probe/shared.py) |
| AC 事件 | [`Collector` 與 `_ACEvents`](../../ecoflow_exporter/collector.py)、[事件回放](../../tests/test_ac_events.py) |
| Mac 採集工具 | [probe/ecoflow-wifi-cloud-probe/](../../probe/ecoflow-wifi-cloud-probe/README.md)、[主程式](../../probe/ecoflow-wifi-cloud-probe/probe.py)、[摘要](../../probe/ecoflow-wifi-cloud-probe/console_view.py) |
| 協議定義與授權 | [vendor/](../../vendor/)、[Protobuf 定義](../../vendor/ef_river3.proto)、[NOTICE](../../NOTICE)、[第三方授權](../../vendor/LICENSE) |

## 建置、抓取與驗證

| 內容 | 路徑 |
|---|---|
| Docker 建置與部署 | [Dockerfile](../../Dockerfile)、[.dockerignore](../../.dockerignore)、[compose.yaml](../../compose.yaml)、[compose.https.yaml](../../compose.https.yaml) |
| 自簽伺服器憑證 | [scripts/generate_tls.py](../../scripts/generate_tls.py)，預設部署位置為忽略的 `secrets/exporter-tls/` |
| vmagent 抓取範例 | [vmagent.yml](../../vmagent.yml) |
| 可選告警與儀表板 | [告警說明](../../examples/ALERTS.md)、[規則](../../examples/vmalert.yml)、[規則測試](../../examples/vmalert.test.yml)、[匯入說明](../../examples/GRAFANA.md)、[儀表板](../../examples/grafana.json) |
| 自動化測試 | [Exporter 測試清單](testing.md#exporter-自動化測試)、[Mac 測試清單](testing.md#mac-採集工具) |
| 容器與發布 | [容器驗證](../../.github/scripts/smoke-container.sh)、[Actions](../../.github/workflows/publish-container.yml) |
| 實機驗證與證據 | [實機腳本](../../validation/live_smoke.py)、[歷次驗證記錄](validation.md) |
| 開發規則與待辦 | [AGENTS.md](../../AGENTS.md)、[開發待辦](roadmap.md) |

## 本機資料

| 用途 | 位置 |
|---|---|
| 本機持久設定 | `config/profile.json`（0600），密碼由 macOS 鑰匙圈管理 |
| 本機根證書、探測結果與實機摘要 | `.agents/certs/`、`.agents/probe/results/`、`.agents/validation/` |
| 本機虛擬環境、筆記和舊交付包 | `.agents/work/`、`.agents/notes/`、`.agents/artifacts/` |

根目錄的 `.agents/` 只供本機使用，已從 Git 與 Docker 建置上下文排除。本專案不應提交真實帳號、密碼、設備 SN、token、採集原始資料或本機憑證。正式部署時，在 Prometheus 或 vmagent 的私有 YAML 中以 `labels.sn` 指定設備，帳密用 Basic Auth 直接配置或引用獨立的憑據檔案。
