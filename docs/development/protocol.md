# RIVER 3 協議、型號識別與唯讀補讀

[Exporter](../../ecoflow_exporter/collector.py) 與 [Mac 探測工具](../../probe/ecoflow-wifi-cloud-probe/probe.py) 共用 `ecoflow_exporter` 套件的 [protocol.py](../../ecoflow_exporter/protocol.py)、[device_models.py](../../ecoflow_exporter/device_models.py)、[recovery.py](../../ecoflow_exporter/recovery.py) 及同一份 [Protobuf 定義](../../vendor/ef_river3.proto)。本頁說明目前原始碼的解碼順序。v0.5.0 加入型號識別，各版本的測試範圍見[驗證記錄](validation.md)。

## 型號識別與解碼器選擇

每條設備會話建立一個 `DeviceDecoder`，在 MQTT 重連時沿用。`DeviceIdentity.from_sn` 去除 SN 兩端空白並轉為大寫，先比對最長前綴。設備別名不參與識別。下表的產品 ID 是整機線索，單靠 ID 無法區分 UPS 子型號。

| SN 前綴 | 初始型號 | 對應產品 ID | 協議能力與依據 |
|---|---|---|---|
| `R655` | RIVER 3 UPS | 17665 | 啟用 `river3`。中國區一台實機的 98 個即時顯示報頭均為此 ID，未收到運行報頭 |
| `R651` | RIVER 3 | 17665 | 啟用 `river3`。[中國區單台實測](validation.md)的 66 個即時顯示報頭均為此 ID，原生 AC 旗標可晚於電量與功率到達 |
| `R654` | RIVER 3 | 17665 | 試用相同解碼器，未經實機驗證 |
| `R631` | RIVER 3 Plus | 17409 | 僅識別，未啟用遙測與補讀 |
| `R331` | DELTA 2 | 未映射 | 僅識別 |
| `R62` | RIVER 2 Pro | 未映射 | 僅識別 |
| 其他 | `unknown` | 未映射 | 可依已知 ID 推測型號，仍停用解碼和補讀 |

R655 的 UPS 標示及報頭觀察見[中國區實測](validation.md#中國區單台-r655-實機驗證)。R631 以及 17665、17409 的對照參考 [ioBroker 的 RIVER 3 和 Plus 資料](https://github.com/foxthefox/ioBroker.ecoflow-mqtt/blob/9df54323e17a90e5c553ba5f10771667bd9ac4fb/lib/ecoflow_data.js#L390-L414)。R331、R62 來自[社群前綴表](https://github.com/MichelFR/ha-ecoflow-iot/blob/main/KNOWN_PREFIXES.md)。社群對照仍需核對設備、地區與韌體。

`DeviceDecoder.decode` 會先檢查同一封包內的全部候選報頭，再決定是否接受任何讀數。判斷整機型號只採用非快取即時 property 的顯示與運行報頭。要求 `product_id` 明確存在且有對照、`pdata` 非空、編碼受支援且內層能通過解析。17665 使用相應的 RIVER 3 訊息類型檢查，17409 只用 Protobuf `Empty` 檢查二進位結構，不解讀 Plus 量測值。BMS 的 `product_type` 和 `product_detail` 可能描述電池組。這些欄位、模組識別碼、自由文字、缺失或未映射的 ID 都不更新整機識別。

| 識別依據 `identification` | 轉換條件 |
|---|---|
| `unknown` | 沒有已知前綴，也沒有可用的整機 ID |
| `sn_prefix` | 已辨認 SN 前綴，尚未取得可核對的 ID |
| `sn_and_product_id` | 已知 ID 與前綴對照相符，保留前綴指出的子型號 |
| `product_id` | 未辨認前綴，只能依 ID 顯示型號。即使 ID 為 17665 也不啟用解碼器 |
| `conflict` | 已知型號與新取得的已映射 ID 不相符，包括同包或跨包出現矛盾的 ID。型號與系列改為 `unknown`，本會話不再採納後續線索 |

遇到衝突時，Collector 清空即時欄位並中止 AC 配對，停止補讀。重連或更換別名不會消除衝突，新的設備會話才會重新判斷。無解碼器時仍可接收識別用報頭，不能以此刷新遙測時間。

`ecoflow_device_info` 只輸出固定對照的型號、系列、識別依據及既有設備別名。值為 1 代表這筆資訊存在，登入前也可出現。它不改變帳號或 SN 的隔離方式。使用者可查閱[機型說明](../devices.zh-TW.md)及[指標](../metrics.zh-TW.md)。

## 收到訊息後的處理順序

1. **判斷來源。** MQTT 僅處理指定設備的 property 與 `get_reply`。retained、讀取回覆和 JSON `latestQuotas` 快照都不能更新即時欄位、型號、最近成功時間或 AC 事件。Mac 可以顯示另行標記為快取的回覆。
2. **解析外層。** `_unpack` 拒絕超過 2,000,000 位元組的 payload。JSON 物件分別讀取 `params` 或快照的 `data.quotaMap`。其他內容先嘗試嚴格 Base64 解碼，失敗時按原始二進位解析 `River3HeaderMessage.header[]`。MQTT 主題是設備歸屬的主要依據。報頭若帶有非空且與目標不符的 `device_sn`，整個報頭的識別與讀數都略過。
3. **處理內層。** 只接受 `enc_type` 為 0 或 1，缺省值為 0。為 1 且 `src != 32` 時，將 `pdata` 每個位元組與 `seq` 低 8 位做 XOR。先完成整包型號判斷，獲准解碼後才按 `cmd_func` 和 `cmd_id` 選取訊息類型。略過空內容、不支援或無法解析的報頭。
4. **擷取欄位。** `_river3` 先按命令從 Protobuf 擷取選用讀數，再處理巢狀統計項和原有純量。`filtered` 將原有純量的名稱轉為底線格式，只接受允許清單內的有限數值或布林值，也可轉換符合格式的數字字串。設備時間 `time_snap` 只保留為原始時間資訊，欄位年齡取本機接收時間。

`decode_message` 是已知協議時可使用的無狀態 RIVER 3 解碼函式，沒有設備會話的識別與 SN 過濾。測試型號、來源隔離或衝突處理時，應使用 `DeviceDecoder` 或經由 Collector 回放。

## 訊息類型與欄位

| 命令組合 | 訊息類型 | 解析重點 |
|---|---|---|
| 254/21 | `River3DisplayPropertyUpload` | 電量、功率、原生 AC 旗標與巢狀顯示統計，另含充放電限制、端口和錯誤碼 |
| 254/22 | `River3RuntimePropertyUpload` | AC 輸出電壓與 PCS 交流、直流側溫度。單有整機 ID 不算即時讀數 |
| 32/2 | `River3CMSHeartBeatReport` | 先進入 `msg32_2_1`，再讀 `cms_batt_soc` 等欄位。缺少子訊息時不刷新電量 |
| 3/1、3/2、3/30、3/50，32/1、32/3、32/50–52，254/24–30 | `River3BMSHeartBeatReport` 候選 | 將 `soc`、`f32_show_soc`、`remain_time` 映射至獨立的 `bms_heartbeat_*` 欄位，避免混用顯示和 CMS 值 |

不同訊息可共用欄位編號。例如顯示封包的 79 是 `flow_info_dcp2_out`，BMS 心跳的 79 才是 `accu_chg_energy`。解碼成功本身無法證明訊息類型正確。

- **SOC** 從 `cms_batt_soc`、`bms_batt_soc`、`bms_heartbeat_display_soc` 和 `bms_heartbeat_soc` 選取最新有效值。閉區間 0–100% 內的小數和 0 都有效。同一封包內的有效候選欄位不會被同名無效值覆蓋。
- **AC 旗標** 只看 `plug_in_info_ac_charger_flag` 的 0 或 1，布林值也可轉換。不能用 `plug_in_info_ac_in_flag`、電壓或功率代替。[AC 事件與配對](architecture.md#ac-事件與配對)另行檢查連續性。
- **功率** 取 `pow_get_ac_in` 作為 AC 輸入，從 `pow_get_ac_out`、`pow_get_ac` 選 AC 輸出。總輸入、總輸出與光伏輸入分別取 `pow_in_sum_w`、`pow_out_sum_w`、`pow_get_pv`。AC 輸出和總輸出以絕對值顯示，單位為 W。

## 按命令選取讀數

[選用欄位表](../../ecoflow_exporter/measurements.py)只接受 32/50 的 26 個 BMS 欄位、254/21 的 21 個顯示欄位及 254/22 的 3 個運行欄位。對每個欄位檢查 `HasField` 後才取值，保留明確的 0。缺值、非法旗標、非有限數和無效百分比不更新舊值。換算後的名稱與單位見[指標表](../metrics.zh-TW.md)。JSON 和其他 BMS 候選命令無法填入這些欄位。

- 32/50 的電壓、電流與容量由 mV、mA、mAh 換算為 V、A、Ah。電流保留正負號。電芯極值和壓差採用設備的獨立欄位。三台實機的電芯陣列曾全為 0，同時最低與最高電壓均超過 3 V。
- 254/21 的 `ac_out_freq` 為 50 Hz，32/2 的同名欄位曾為 88。充放電限制也因報文而異，這些值只採用 254/21。
- 254/22 的輸出電壓與輸入接入狀態各自獨立。即使輸入電壓或電流為 0，也不能據此宣告停電。運行報文可能相隔數分鐘，讀數到期後省略，不提高有效期限或額外輪詢。

這些欄位各自計算接收時間，不參與就緒判斷、補讀或 AC 事件配對。詳見[合成回放](../../tests/test_extra_readings.py)和[三台實機記錄](validation.md)。

## AC 輸出累計電量

只在 254/21 中依序讀取下列欄位。欄位名稱後的數字為 Protobuf 欄位編號，類型值 2 代表 AC 輸出電量。

```text
River3DisplayPropertyUpload
└─ display_statistics_sum (463)
   └─ list_info[] (1)
      ├─ statistics_object (1)   = 2 (STATISTICS_OBJECT_AC_OUT_ENERGY)
      └─ statistics_content (2)  = uint32
```

先用 `HasField` 確認父欄位存在，再逐項確認類型與值都有提供。類型為 2 且明確給出 0 時保留 0 Wh。只有類型、缺少內容或空清單時，保留舊值原有的接收時刻。同包有多個有效項目時取最後一筆，包括讀數回落，不做加總。完成後從暫時的訊息物件清除統計清單，避免將整個清單展開到純量欄位。JSON 同名鍵不能寫入這筆讀數。

內部鍵為 `ac_output_energy_wh`，輸出 Gauge `ecoflow_ac_output_energy_wh`。兩台 R655 的[短期實測](validation.md#開發前的實機協議觀察)支持每單位約 1 Wh。累計起點、跨日、重啟及溢出行為仍待驗證。這是 AC 端供給負載的累計讀數，無法直接推算某段期間的市電費用或 UPS 損耗。

類型 6 和 7 分別代表 AC、光伏輸入。三台實測中只有一台 R651 的類型 6 帶值，觀察期間維持 1，無法核實其單位與累計行為。電池的 `accu_chg_energy`、`accu_dsg_energy` 另屬 BMS 心跳，不能用 Ah 讀數代替。上述四項都不輸出，也不補 0。

## 按需補讀

[ReadRecovery](../../ecoflow_exporter/recovery.py) 在 MQTT 連線、訂閱成功且解碼器允許時才評估。Exporter 與 Mac 工具都將允許檢查和發送入隊放在處理即時型號變化的同一把鎖內。Mac 還需選擇啟用按需讀取。

| 條件 | 結果 |
|---|---|
| 未收到即時資料，或 SOC、原生 AC 旗標任一組沒有有效候選值 | `no_data` |
| 曾上報的 AC 輸入或輸出功率組沒有有效候選值 | `no_data` |
| 各組都有有效候選，但至少一組的有效候選全部過期 | `stale_data` |
| 必要欄位與已上報的 AC 功率組均有新鮮有效值 | 不發送 |

從未上報的功率組跳過檢查。AC 輸出累計電量不參與補讀，曾上報後過期也不觸發。缺值優先於過期，兩者共用該設備的冷卻計時。Exporter 在同一設備會話內重連也保留冷卻。用單調時鐘在發送前預留本次嘗試，預設 30 秒後才能再試，即使本機排入佇列失敗也相同。正常推送時不固定輪詢。Exporter 在同一連線內，單台設備有尚未收到 PUBACK 的 GET 時會暫停該設備的新補讀，其他設備仍可以補讀。

Exporter 只對指定設備的固定 `/thing/property/get` 發送空 Protobuf GET，QoS 1，`retain=False`。唯一報頭含 `src=32`、`dest=32`、`seq` 和 `from=Android`，不含 `pdata`、`cmd_func`、`cmd_id` 或設備設定。Mac 工具另保留唯讀 JSON `latestQuotas` 格式。成功入隊、收到回覆及收到新鮮 property 是三個獨立觀察點。

## 新增協議前的驗證

先用合成封包覆蓋缺欄位、明確的 0、重複項、不同設備混包、型號衝突及快取。新機型需分別驗證原生欄位、單位、AC 旗標與唯讀補讀行為，才能啟用解碼器。詳見[測試指南](testing.md)及[待辦清單](roadmap.md)。

[NOTICE](../../NOTICE) 記錄第三方 schema 與 GET 來源。更新時保留[第三方授權](../../vendor/LICENSE)，勿直接修改產生的 [ef_river3_pb2.py](../../vendor/ef_river3_pb2.py)。

## Mac 探測工具的協議參考

- RIVER 3 雲端協議、Protobuf 定義、GET 請求與用戶端 ID 格式參考 [`tolwi/hassio-ecoflow-cloud` de02d680](https://github.com/tolwi/hassio-ecoflow-cloud/tree/de02d680cdfe1adcec60c43047ff3ed3da15e0ee)，授權為 Apache-2.0。[vendor](../../vendor/) 保留未修改的 `.proto` 和 `_pb2.py`。
- 中國區手機號碼登入參考 [`nphil/ha-ecoflow-iot` e4f14d20](https://github.com/nphil/ha-ecoflow-iot/blob/e4f14d204e44e49cf76e2e874e71d5ea22776a4f/custom_components/ecoflow_iot/eflib/login.py)，並以 [`rabits/ha-ef-ble` v1.3.0](https://github.com/rabits/ha-ef-ble/blob/v1.3.0/custom_components/ef_ble/eflib/login.py) 交叉核對。探測工具獨立實作其請求格式。
- [`domhughes/ecoflow-river3-desk-ups-ha`](https://github.com/domhughes/ecoflow-river3-desk-ups-ha) 提供海外 RIVER 3 UPS 的 App 雲端案例。
- 舊型號使用 TCP 8055 的 [`iTechMedic/ha-ecoflow-local`](https://github.com/iTechMedic/ha-ecoflow-local) 支援表未列出 RIVER 3。
- Protobuf GET 的格式參考 [ioBroker RIVER 3 prepareProtoCmd](https://github.com/foxthefox/ioBroker.ecoflow-mqtt/blob/9df54323e17a90e5c553ba5f10771667bd9ac4fb/lib/dict_data/ef_river3_data.js#L3225)。其他型號曾有關閉 App 後停止更新、定期 GET 後恢復的[社群記錄](https://github.com/tolwi/hassio-ecoflow-cloud/issues/830)。
- 官方開放平台的介面說明見 [EcoFlow 開發文件](https://developer.ecoflow.com/us/document/generalInfo)。

上述社群案例可用於比對協議。中國區機型的支援範圍仍以[實機記錄](validation.md)為準。
