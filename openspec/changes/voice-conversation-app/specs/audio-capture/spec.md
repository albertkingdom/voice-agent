## ADDED Requirements

### Requirement: 瀏覽器音訊錄製
系統 SHALL 使用瀏覽器 MediaRecorder API 錄製使用者麥克風輸入，並以 PCM16 格式輸出音訊資料。

#### Scenario: 開始錄音
- **WHEN** 使用者按下開始對話按鈕
- **THEN** 系統請求麥克風權限，取得授權後開始錄製音訊

#### Scenario: 麥克風權限被拒
- **WHEN** 使用者拒絕麥克風權限
- **THEN** 系統顯示錯誤提示，說明需要麥克風權限才能使用語音功能

### Requirement: 音訊串流傳輸
系統 SHALL 將錄製的音訊以 chunk 方式透過 WebSocket 即時傳送至後端，chunk 大小不超過 100ms 的音訊資料。

#### Scenario: 正常串流
- **WHEN** 錄音進行中且 WebSocket 連線正常
- **THEN** 系統每 100ms 將音訊 chunk 傳送至後端

#### Scenario: WebSocket 連線中斷
- **WHEN** 串流過程中 WebSocket 連線中斷
- **THEN** 系統停止錄音、顯示連線錯誤，並嘗試重新連線

### Requirement: 停止錄音
系統 SHALL 在使用者手動停止或 VAD 偵測到靜音時停止錄音並關閉音訊串流。

#### Scenario: 手動停止
- **WHEN** 使用者按下停止按鈕
- **THEN** 系統立即停止錄音並送出串流結束信號

#### Scenario: VAD 靜音停止（本地模型）
- **WHEN** 使用本地模型且偵測到靜音超過設定閾值
- **THEN** 系統自動停止錄音並送出串流結束信號
