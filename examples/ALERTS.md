# EcoFlow 告警範例

[vmalert.yml](vmalert.yml) 適用於 v0.2.0 的 `/probe` 和 [vmagent 範例](../vmagent.yml)。預設每 15 秒抓取和評估一次。Exporter 提供指標，vmalert 或 Prometheus 評估規則，Alertmanager 負責通知。

## 啟用前核對

1. 在資料來源查詢 `up{job="ecoflow"}`，確認每台設備都有自己的 `instance` 別名，並且同一 job 內沒有重名。別名會出現在通知中。若更改 job 名稱，請同步修改整份規則。
2. 將最後一條 `EcoFlowTargetMissing` 的 `home-ups` 換成實際別名。多台設備要逐台列入預期清單，新增、改名或移除目標時同步維護。即使其中一台從未成功寫入任何樣本，仍可單獨檢出。
3. 只將 `vmalert.yml` 掛載到規則目錄。使用 [vmalert](https://docs.victoriametrics.com/victoriametrics/vmalert/) 時加入 `-rule=/etc/vmalert/vmalert.yml`，確認已設定 `-datasource.url` 與 `-notifier.url`。使用 [Prometheus](https://prometheus.io/docs/prometheus/latest/configuration/alerting_rules/) 時在 `rule_files` 加入容器內的完整路徑，並確認 `alerting.alertmanagers` 已指向通知服務。只需一套評估器載入這組規則。
4. 重載規則後檢查評估結果，並另行測試通知送達。若要收到短暫事件，請讓對應通知路由的分組等待與分組間隔短於告警持續時間。資料寫入延遲、評估延遲和通知分組都會影響送達時間。

以下是兩台設備的目標消失規則，替換原規則的 `expr` 即可。單獨檢查整個 job 會漏掉部分目標消失的情況。

```yaml
expr: |
  absent_over_time(up{job="ecoflow", instance="home-ups"}[1m])
  or absent_over_time(up{job="ecoflow", instance="office-ups"}[1m])
```

採集端為設備指標和 `up` 附加 `instance`、`sn`。Exporter 的設備指標另有 `device`。規則匹配同一台設備後，只從原始標籤保留 `job`、`instance`。請沿用不含帳密或序號的別名與外部標籤。

## 如何判讀

| 告警 | 條件 | 何時觸發 |
|---|---|---|
| `EcoFlowACDisconnected` | 有效的 AC 接入旗標為 0 | 下一次評估 |
| `EcoFlowACBriefInterruption` | 最近 2 分鐘觀察到中斷和恢復計數增加，最新完整中斷短於 15 秒，AC 已接入 | 下一次評估，計數增量離開視窗後解除 |
| `EcoFlowBatteryLow` | 10% ≤ 電量 < 30% | 下一次評估 |
| `EcoFlowBatteryCritical` | 電量 < 10%，包括 0% | 下一次評估，取代低電量提醒 |
| `EcoFlowMQTTUnavailable` | 抓取成功，MQTT 連線或訂閱為 0 | 持續 1 分鐘 |
| `EcoFlowTelemetryUnavailable` | 抓取成功，未回報 MQTT 中斷，但 `probe_success` 為 0 或缺失 | 持續 2 分鐘，給首次上報和補讀留時間 |
| `EcoFlowScrapeFailed` | 近期 `up` 為 0 | 持續 1 分鐘 |
| `EcoFlowTargetMissing` | 預期設備最近 1 分鐘沒有任何 `up` 樣本 | 再持續 1 分鐘 |

**AC 旗標表示設備觀察到的接入狀態。** 請先在安全的測試條件下核對設備旗標和實際市電。功率為 0、MQTT 失聯、資料過期都無法證明停電。資料失效時，電量或 AC 告警可能解除，這時要查看獨立的採集告警。若監控服務或通知網路也同時停電，需靠獨立供電及其他通知通道。

例如，兩次抓取時 AC 都是 1，期間 exporter 收到 `1 → 0 → 1` 並量得 7 秒，短暫中斷規則仍能發現事件。若中斷恰好跨過抓取時刻，可能先收到 AC 未接入，再收到短暫中斷。視窗內多次事件可能合併，只顯示最近一次完整時長。這條告警解除代表事件離開視窗或條件不再成立，實際恢復時間請查 `ecoflow_ac_last_restore_timestamp_seconds`。

事件計數按會話保存。首次抓取前、重啟或會話回收時可能缺少比較基線。雲端沒有送達的變化無法還原，跨斷線或資料過期的中斷也不推算時長。若調整抓取頻率，請一併檢查 15 秒短時門檻、1 分鐘抓取視窗和 2 分鐘計數視窗，為計數變化保留至少兩個樣本。

## 離線驗證

從倉庫根目錄執行。測試使用[合成序列](vmalert.test.yml)，無須帳號、設備或通知服務。修改規則中的別名或門檻時，要同步更新測試。

```sh
cd examples
promtool check rules vmalert.yml
promtool test rules vmalert.test.yml
vmalert -dryRun -rule=vmalert.yml
vmalert-tool unittest -disableAlertgroupLabel -files=vmalert.test.yml
```

已用 promtool 3.17.0 和 VictoriaMetrics 1.158.0 驗證八條規則。VictoriaMetrics 官方壓縮包的執行檔為 `vmalert-prod` 和 `vmalert-tool-prod`，請按安裝方式替換命令名稱。`-disableAlertgroupLabel` 用於讓兩套測試共用預期標籤。測試覆蓋告警觸發、解除、計數重置、無法配對的事件、低電量分級、失聯和多設備目標消失。實際供電與通知送達仍須另行驗證。
