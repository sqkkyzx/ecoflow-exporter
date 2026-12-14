# 專案來源與資料索引

所有路徑都相對於專案根目錄；本文件不依賴開發機的絕對路徑。

| 內容 | 路徑 |
|---|---|
| 啟動與版本 | [exporter.py](../exporter.py)、[build_info.py](../build_info.py) |
| 設定與 HTTP／TLS | [config.py](../config.py)、[web.py](../web.py) |
| 登入、採集與會話 | [cloud.py](../cloud.py)、[collector.py](../collector.py)、[sessions.py](../sessions.py) |
| 即時資料與診斷指標 | [metrics.py](../metrics.py) |
| 共用協議、補讀與 Mac 入口 | [protocol.py](../protocol.py)、[recovery.py](../recovery.py)、[shared.py](../probe/ecoflow-wifi-cloud-probe/shared.py) |
| Docker 部署 | `Dockerfile`、`compose.yaml`、`compose.https.yaml` |
| 自簽伺服器憑證 | [scripts/generate_tls.py](../scripts/generate_tls.py)，輸出到忽略的 `secrets/exporter-tls/` |
| vmagent 抓取範例 | `vmagent.yml` |
| 可選告警與儀表板 | [告警說明](../examples/ALERTS.md)、[規則](../examples/vmalert.yml)、[規則測試](../examples/vmalert.test.yml)、[匯入說明](../examples/GRAFANA.md)、[儀表板](../examples/grafana.json) |
| AC 事件與容器測試 | [事件回放](../test_ac_events.py)、[容器驗證](../.github/scripts/smoke-container.sh) |
| Mac 採集工具 | `probe/ecoflow-wifi-cloud-probe/` |
| 協議 schema 與授權 | [vendor/](../vendor/)、[NOTICE](../NOTICE) |
| 自動化測試 | `test_config.py`、`test_diagnostics.py`、`test_exporter.py`、`test_metrics.py`、`test_protocol.py`、`test_pool.py`、`test_transport.py`、`test_live_smoke.py`、`probe/ecoflow-wifi-cloud-probe/test_*.py` |
| 驗證記錄 | `VALIDATION.md`, `validation/` |
| 本機持久設定 | `config/profile.json`（0600），密碼由 macOS 鑰匙圈管理 |
| 本機根證書、探測結果與實機摘要 | `.agents/certs/`、`.agents/probe/results/`、`.agents/validation/` |
| 本機虛擬環境、筆記和舊交付包 | `.agents/work/`、`.agents/notes/`、`.agents/artifacts/` |
| 開發規則與待辦 | [AGENTS.md](../AGENTS.md)、[TODO.md](../TODO.md) |

根目錄的 `.agents/` 只供本機使用，已從 Git 與 Docker 建置上下文排除。本專案不應提交真實帳號、密碼、設備 SN、token、採集原始資料或本機憑證。正式部署時，在 Prometheus 或 vmagent 的私有 YAML 中以 `labels.sn` 指定設備，帳密用 Basic Auth 直接配置或引用獨立的憑據檔案。
