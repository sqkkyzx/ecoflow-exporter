# EcoFlow RIVER 3 UPS 最終落地方案

## 目標

在手機 App 不常駐、甚至完全退出時，持續取得中國區「睿 RIVER 3 UPS」的電量、AC 輸入和 AC 接入狀態，交給 vmagent，再由既有 VictoriaMetrics／Grafana／vmalert 告警。

## 最終架構

```text
RIVER 3 UPS（R655）
  → EcoFlow 中國區 App 雲端 MQTT（TLS）
  → ecoflow-exporter:9098/probe
  → vmagent
  → VictoriaMetrics / vmalert / 通知
```

Exporter 按目標配置指紋在進程內維持 MQTT 會話。相同配置在閒置期限內的後續 `/probe` 只續租並讀取一次快照，以同一時刻判斷 `probe_success` 和各項指標。新目標先使用過期會話釋出的名額。若仍滿載，回 HTTP 503 並增加 `ecoflow_exporter_sessions_rejected_total`。`/metrics` 只提供會話池統計。

## 按需補讀

Exporter 不採用固定每 60 秒請求。連線和訂閱成功後：

- 沒有任何有效非快取資料，發送一次空 Protobuf GET。
- 取有效來源中最新的 SOC，支援顯示封包、BMS 心跳和 CMS 心跳內的 `msg32_2_1.cms_batt_soc`。沒有 0–100% 的讀數，或原生 AC 旗標缺失或不為 0／1，視為缺資料並按冷卻時間補讀。
- 若電量、AC 旗標或曾收到的 AC 輸入／輸出功率沒有新鮮的有效候選值，按需補讀。從未上報的功率不觸發請求。
- 資料正常時不發送。
- 每次嘗試後預設等待 30 秒；get_reply、retained 和快取回覆不刷新即時欄位時間。

這個 GET 只含 `src`、`dest`、`seq`、`from`，沒有 `pdata`、`cmd_func`、`cmd_id` 或設備設定，不包含任何控制命令。

## 核心判斷

- AC 是否接入只使用 `plug_in_info_ac_charger_flag`。
- 不用 AC 輸入功率為 0、AC 電壓為 0 或輸出功率推導停電。
- 每個欄位獨立計算新鮮度；其他欄位更新不會刷新 AC flag。
- 過期、斷線或未訂閱時省略物理數值 series，另保留 `available`、`age`、連線和錯誤指標。
- AC 輸出功率用絕對值展示；原始方向不作市電判斷。

## 部署

在專案根目錄執行以下命令。預設埠為 9098。Compose 從 GHCR 拉取已發布映像；每個 target 的帳密與 SN 由 vmagent `/probe` 配置傳入。相同配置會復用進程內 MQTT session，閒置 TTL 到期後才關閉。

```sh
cp .env.example .env
chmod 600 .env
docker compose pull
docker compose up -d
```

部署檔未使用 privileged、host network、USB 或藍牙。

## 已知邊界

- 已實測目標是中國區 RIVER 3 UPS，SN 前綴 R655；R654 使用同一 schema，可配置嘗試。
- 官方 `iot-open` API 在中國區實測返回服務不可用；此方案使用 App 帳密登入和 App MQTT certification，不是官方 AK/SK API。
- RIVER 3 UPS 官方手冊沒有 Plus 的 USB-B／Power Manager 通訊路徑，因此沒有套用 RIVER 3 Plus 的 USB/NUT 方案。
- Docker image build、容器運行和 VM/CT 部署尚未在本機驗證；本機 Docker CLI/daemon 不存在。
