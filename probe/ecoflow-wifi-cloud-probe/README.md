# 在 Mac 上檢查 RIVER 3 與 RIVER 3 UPS 雲端資料

這是選用的短期唯讀工具，可檢查中國區 EcoFlow App 登入、訂閱及設備上報。它不會修改設備設定或發送通知。長期監測請使用 [Exporter](../../README.zh-TW.md)。

## 第一次使用

1. 確認設備已綁定帳號、連上 Wi-Fi 且在 App 中顯示在線。準備完整 SN、中國區手機號碼與 App 密碼，簡訊驗證碼無法代替密碼。
2. 安裝 Python 3.10 或更新版本，保留完整專案目錄。在 Finder 雙擊 [start.command](start.command)，或在本目錄的 Terminal 執行下列命令。

   ```zsh
   ./start.command
   ```

3. 選 **1** 進行 10 分鐘的純訂閱測試。**手動輸入的密碼和金鑰會顯示在終端機中。** 請在私密環境操作，避免錄影或共享畫面。

啟動器會在專案的 `.agents/work/ecoflow-probe-runtime/` 建立獨立環境，首次執行時下載依賴。它將 macOS 系統根憑證匯出到 `.agents/certs/mac-system-roots.pem`，只供此程序驗證 TLS，不修改系統信任設定。

登入成功後，手機號碼和 SN 保存在本機 `config/profile.json`（權限 `0600`）。App 密碼存入 macOS 鑰匙圈，服務名稱為 `ecoflow-wifi-cloud-probe`。拒絕鑰匙圈存取時，工具會提示無法讀取或儲存密碼，不會改存明文。下次選 1 可重用已儲存的資料。

## 選單

| 選項 | 用途 |
|---|---|
| 1 | 中國區 App 雲端 MQTT。只訂閱指定設備，不發送讀取請求。 |
| 2 | 檢查指定區網 IP 的 TCP 8055 連通性。連線成功無法證明設備支援早期協議，失敗也可能是網路隔離。 |
| 3 | 使用已有的官方 AccessKey 和 SecretKey，預設測試中國區。設備清單中有該 SN 仍可能缺少讀取權限或收到 HTTP 503。 |
| 4 | 更換帳號、密碼或設備 SN。登入成功後才更新本機設定。 |
| 5 | 查看最近一次採集的中文摘要，不建立 MQTT 連線。也可雙擊 [view-current.command](view-current.command)。 |
| 6 | 完全退出手機 App 後再測試。訂閱成功且缺值或過期時，才向指定設備發送唯讀 Protobuf GET。每次嘗試後預設至少等待 30 秒。 |

摘要預設每 10 秒顯示連線狀態、電池電量、AC 輸入與輸出功率（W）、AC 輸出累計電量（Wh）、AC 接入旗標與各欄位接收時間。加上 `--verbose` 可在 Terminal 顯示詳細 JSON。按 Ctrl+C 可停止測試。

自 v0.8.0 起，摘要還會在收到有效 BMS 心跳後顯示電池電壓、帶正負號的電流、溫度、循環次數及健康度。這一行只列出連線期間仍新鮮的欄位。詳情中的其他選用讀數與 [Exporter 指標](../../docs/metrics.zh-TW.md) 使用相同單位，欄位鍵不含 `ecoflow_` 前綴。

「AC 輸出累計電量」取自設備的原生讀數（`ac_output_energy_wh`），代表 AC 輸出端供給負載的電量。起算時間與重置條件尚未確認，不能單憑這項讀數推算市電費用或 UPS 自身損耗。未上報時顯示「尚未收到」，明確的 0 會顯示為 0 Wh。快取回覆不會更新即時摘要，這個欄位缺失或過期也不會觸發補讀。

## 設備型號識別

v0.5.0 在摘要中增加推測型號與識別依據，識別結果改變時會提前顯示。App MQTT 模式下使用[共用型號表](../../docs/devices.zh-TW.md)比對指定設備的 SN 前綴。只有非快取的即時顯示或運行封包可提供產品 ID 線索。識別過程不查詢帳號下的其他設備，也不新增讀取請求。

- `R655` 推測為 RIVER 3 UPS，`R651` 與 `R654` 推測為 RIVER 3。三者共用 RIVER 3 解碼器，`R654` 尚待實機驗證。若 `R651` 在選項 1 沒有上報，可用選項 6 驗證按需補讀。
- `R631`、`R331`、`R62` 分別提示 RIVER 3 Plus、DELTA 2、RIVER 2 Pro，僅識別型號。未知前綴即使收到已知產品 ID，也只顯示提示。這些情況下即使選 6，工具也不解碼讀數或發送 GET。
- 識別資訊衝突時，工具會清空即時讀數，本輪不再解碼或補讀。請核對 App 的設備資訊和指定的 SN。

新版結果檔的 `snapshot` 和 `summary` 會保存 `device_info`，包含 `model`、`series`、`identification`。識別依據為 `sn_prefix`、`product_id`、`sn_and_product_id`、`unknown` 或 `conflict`。原始產品 ID 不寫入結果檔。選項 5 也能讀取沒有型號資訊的舊檔。

## 雲端測試順序

1. 確認 RIVER 3 已在官方 App 綁定並連接 Wi-Fi，在 App 能看到在線資料。
2. 選 1，等待「設備資料訂閱成功」。詳細結果的 `mqtt_connect` 和 `mqtt_subscribe` 都應顯示 `success=true`。
3. 退出手機 App，觀察摘要中的電量與 AC 接收時間是否持續更新。測試結束後，檢查結果檔的 `decoded_live_messages`。
4. 若只有快取資料，完全退出手機 App，再用選項 6 對照。不同韌體可能未提供全部欄位。AC 狀態只看 `plug_in_info_ac_charger_flag`。
5. 若要測掉電，請自行選擇不影響重要負載的時機，只切斷設備的市電輸入，保持採集與網路供電。觀察旗標，再恢復市電。工具不會自動操作設備。

**功率為 0 W、電壓為 0 V 或資料缺失都無法單獨證明停電。** 請先核對設備回報與實際市電狀態。

每個欄位都有獨立 `age_seconds` 和 `stale`。其他欄位更新不會刷新 AC 旗標。`ac_charger_flag_state` 的 `flag_on`／`flag_off` 僅指協議旗標，`unknown` 表示未取得、斷線或過期。MQTT 接收時間可能與設備採樣時間不同。工具保留 `device_time_raw` 的原始值。保留訊息與 `get_reply` 一律標記為 `cached`，不會更新即時旗標。

## 進階執行

以下命令在本工具目錄執行。先用啟動器建立環境並匯出系統根憑證。在同一個 Terminal 中指定憑證檔案，保持 TLS 驗證開啟。

```zsh
export SSL_CERT_FILE="../../.agents/certs/mac-system-roots.pem"
```

若只訂閱時收不到資料，可測試按需唯讀 `latestQuotas` 請求。

```zsh
../../.agents/work/ecoflow-probe-runtime/bin/python probe.py cloud --seconds 600 --request-snapshot
```

要對照 App 退出後的按需讀取，可使用主選單 6 或下列命令。

```zsh
../../.agents/work/ecoflow-probe-runtime/bin/python probe.py cloud --seconds 600 --request-snapshot --request-format protobuf
```

工具只發布到當前 SN 的 `/thing/property/get`，不具備任意 topic 或 `set` 控制入口。讀回的 snapshot 可能是雲端快取，與即時 property 推送分開記錄。僅取得快取不能當作持續監控成功。

電量接受顯示封包、BMS 與 CMS 心跳中 0–100% 的讀數。AC 旗標只接受 0／1。同組任一候選有效且新鮮即可。AC 輸入和輸出功率若從未上報，不觸發補讀。預設接收超過 120 秒才算過期，`--read-cooldown` 預設 30 秒。快取回覆不會刷新即時欄位的時間。

僅在持有對應海外區官方金鑰時才使用下列命令，請勿跨區反覆登入。

```zsh
../../.agents/work/ecoflow-probe-runtime/bin/python probe.py official --host api.ecoflow.com
```

## 結果與故障定位

雲端測試結果預設保存在專案根目錄下的 `.agents/probe/results/cloud-*.jsonl`，權限 0600。若新目錄沒有結果，摘要工具會讀取舊版的 `results/`。結果檔只保存白名單指標、接收時間、封包種類與階段結果。不包含帳密、token、MQTT 密碼、完整 SN、User ID 或原始封包。結果目錄與本機 profile 已由根目錄 `.gitignore` 排除，不應上傳到公開倉庫。

| 現象 | 如何處理 |
|---|---|
| `/auth/login` 失敗 | 核對手機號碼與 App 密碼。工具不會重試登入或處理簡訊及圖形驗證。 |
| `/iot-auth/app/certification` 失敗 | 登入後尚未取得 MQTT 憑據，無法據此判定設備相容性。 |
| MQTT 連線或訂閱失敗 | 核對憑據、權限、帳號地區和設備 SN。保持 TLS 驗證開啟。 |
| 已收到訊息，卻沒有讀數 | 檢查[型號支援範圍](../../docs/devices.zh-TW.md)與封包格式。缺值請留空。 |
| `decoded_live_messages=0` | 尚未收到能解析的即時上報。即使 `get_reply` 中有欄位也可能是快取。 |
| 關閉 App 後停止更新 | 用選項 6 對照。請先確認設備可持續上報再設定正式告警。 |

遇到斷線或授權遭拒時，請先檢查失敗階段。這個工具適合短時間檢查，持續重連與憑據更新由 exporter 處理。

[歷次驗證](../../docs/development/validation.md) · [協議與參考來源](../../docs/development/protocol.md#mac-探測工具的協議參考) · [來源聲明](../../NOTICE) · [第三方授權](../../vendor/LICENSE)
