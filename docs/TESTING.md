# 測試與證據索引

## Mac 採集工具

位於 `probe/ecoflow-wifi-cloud-probe/`。依賴安裝方式見 [開發指南](../AGENTS.md)。在專案根目錄分開執行兩組測試。

- `probe.py`：中國區 App login、MQTT certification、RIVER 3 protobuf 解碼和按需 GET。
- `credential_store.py`：macOS Keychain 密碼保存。
- `profile_store.py`：手機號／SN 本機設定保存。
- `console_view.py`：繁體中文摘要。
- `read_recovery.py` 從根目錄的 `recovery.py` 匯入與 exporter 共用的有效性與補讀規則。
- `test_*.py`：解碼、Keychain mock、profile、摘要、新鮮度和 recovery 測試。
- 專案根目錄下的 `.agents/probe/results/` 保存歷次採集 JSONL。

執行：

```sh
python -m unittest discover -s probe/ecoflow-wifi-cloud-probe -p 'test_*.py' -v
```

## Exporter 自動化測試

| 檔案 | 主要覆蓋 |
|---|---|
| [test_protocol.py](../test_protocol.py) | CMS 巢狀電量、明確的零、混合封包衝突、缺值不刷新 |
| [test_exporter.py](../test_exporter.py) | 設定與遮蔽、TLS 與授權錯誤、HTTP、重連、補讀、120 秒邊界與單次快照 |
| [test_metrics.py](../test_metrics.py) | 有效來源、可用性、數值省略、單位和標籤 |
| [test_pool.py](../test_pool.py) | 滿載保護、503、回收、建立失敗回滾、併發停止與共用期限 |
| [test_live_smoke.py](../test_live_smoke.py) | 合成 HTTP 回應、根證書、洩漏攔截、過期補讀與恢復驗收 |

```sh
python -B -m unittest discover -s . -p 'test_*.py' -v
```

## 真實設備端到端測試

只在有實機測試需求時執行。先用 Mac 啟動器建立本機 profile 和鑰匙圈項目，確認 `127.0.0.1:9098` 可用。針對手機 App 退出的測試，先完全退出 App，並記錄測試期間有無開啟設備頁。腳本無法自行判定手機狀態。

```sh
python -B validation/live_smoke.py
python -B validation/live_smoke.py --check-recovery
```

兩個命令是獨立測試，各建立一個短期會話。用本機鑰匙圈密碼和設定建立回環 HTTP 請求，從每次 `/probe` 回應驗證 `probe_success`、SOC、AC、欄位年齡、可用性和計數，不額外呼叫會話池。寫檔前檢查有無帳密或完整 SN。摘要和最後一次抓取的指標保留在 `.agents/validation/` 下。

- 一般測試每 10 秒抓取本機 HTTP 一次，約 150 秒。結束時要求已登入、取得即時資料、電量與 AC 旗標有效且只登入一次。輸出至 `live/`。
- `--check-recovery` 每秒抓取本機 HTTP，最多 6 分鐘，雲端仍僅按需補讀。先觀察到就緒，再觀察到核心欄位超過 120 秒、過期補讀計數增加且未全部入隊失敗、重新就緒，才記錄 `recovery_observed=true` 並結束。輸出至 `recovery/`。若設備持續上報而未過期，這項測試沒有足夠證據，會以非零碼結束。觀測到恢復不能單獨證明是 GET 引起。

腳本優先使用顯式設定的 `SSL_CERT_FILE`。macOS 未指定時，復用或從系統根證書匯出 `.agents/certs/mac-system-roots.pem`。全程驗證 TLS。排查時留意 `tls_certificate`、`tls`、`dns`、`timeout` 和 `network`，另查 HTTP 狀態碼、雲端授權碼和 MQTT 拒絕碼。歷次結果見 [驗證記錄](../VALIDATION.md)。
