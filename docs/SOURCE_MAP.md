# 專案來源與資料索引

所有路徑都相對於專案根目錄；本文件不依賴開發機的絕對路徑。

| 內容 | 路徑 |
|---|---|
| Exporter 程式 | `exporter.py`, `metrics.py`, `protocol.py`, `recovery.py` |
| Docker 部署 | `Dockerfile`, `compose.yaml` |
| vmagent 抓取範例 | `vmagent.yml` |
| Mac 採集工具 | `probe/ecoflow-wifi-cloud-probe/` |
| 協議 schema | `vendor/`, `probe/ecoflow-wifi-cloud-probe/vendor/` |
| 自動化測試 | `test_exporter.py`、`test_metrics.py`、`test_protocol.py`、`test_pool.py`、`test_live_smoke.py`、`probe/ecoflow-wifi-cloud-probe/test_*.py` |
| 驗證記錄 | `VALIDATION.md`, `validation/` |
| 本機持久設定 | `config/profile.json`（0600），密碼由 macOS 鑰匙圈管理 |
| 本機根證書、探測結果與實機摘要 | `.agents/certs/`、`.agents/probe/results/`、`.agents/validation/` |
| 本機虛擬環境、筆記和舊交付包 | `.agents/work/`、`.agents/notes/`、`.agents/artifacts/` |
| 開發規則與待辦 | [AGENTS.md](../AGENTS.md)、[TODO.md](../TODO.md) |

根目錄的 `.agents/` 只供本機使用，已從 Git 與 Docker 建置上下文排除。本專案不應提交真實帳號、密碼、設備 SN、token、採集原始資料或本機憑證。正式部署時，帳號、密碼和 SN 應放在 Prometheus/vmagent 的受限 target 配置中。
