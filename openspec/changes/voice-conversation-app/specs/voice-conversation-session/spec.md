## ADDED Requirements

### Requirement: Session 建立
系統 SHALL 在使用者開始對話時建立新的 voice session，並分配唯一 session ID。

#### Scenario: 建立新 session
- **WHEN** 使用者開始新對話
- **THEN** 後端建立 session 並回傳 session ID 給前端

#### Scenario: 重複建立 session
- **WHEN** 已有 active session 的情況下再次觸發開始對話
- **THEN** 系統關閉舊 session 並建立新 session

### Requirement: 多輪對話歷史維護
系統 SHALL 在 session 存續期間維護完整的對話歷史，供模型生成回應時作為上下文。

#### Scenario: 歷史傳遞
- **WHEN** 使用者發出第 N 輪對話（N > 1）
- **THEN** 後端將前 N-1 輪的對話記錄作為 context 傳遞給模型

#### Scenario: Context 超出模型上限
- **WHEN** 對話歷史超出所選模型的 context window
- **THEN** 系統保留最近 N 輪對話，移除最早的記錄，並通知前端 context 已截斷

### Requirement: Session 終止
系統 SHALL 在使用者主動結束對話或連線逾時時正確釋放 session 資源。

#### Scenario: 使用者主動結束
- **WHEN** 使用者關閉對話介面或按下結束按鈕
- **THEN** 後端關閉與模型的連線並清除 session 資料

#### Scenario: 連線逾時
- **WHEN** WebSocket 連線閒置超過 30 秒
- **THEN** 系統自動終止 session 並釋放資源
