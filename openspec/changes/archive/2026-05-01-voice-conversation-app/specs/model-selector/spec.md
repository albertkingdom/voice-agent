## ADDED Requirements

### Requirement: 模型列表顯示
系統 SHALL 在前端顯示所有可用模型的選擇器，並標示各模型的類型（Cloud API / 本地）。

#### Scenario: 載入模型列表
- **WHEN** 使用者開啟應用程式
- **THEN** 前端從後端取得可用模型清單，顯示模型名稱與類型

#### Scenario: 本地模型不可用
- **WHEN** 後端無法連接至本地模型服務
- **THEN** 該模型在選擇器中顯示為不可用狀態，使用者無法選擇

### Requirement: 對話前切換模型
系統 SHALL 允許使用者在 session 開始前自由選擇要使用的模型。

#### Scenario: 選擇模型
- **WHEN** 使用者在 session 開始前選擇模型
- **THEN** 系統記錄選擇，下次 session 建立時使用該模型

### Requirement: 對話中切換模型
系統 SHALL 允許使用者在 session 進行中切換模型，切換後立即以新模型繼續對話。

#### Scenario: 對話中切換
- **WHEN** 使用者在 session 進行中選擇不同模型
- **THEN** 系統結束當前 session、以新模型建立新 session，並保留對話歷史作為新 session 的初始 context

#### Scenario: 切換至需要 API key 的模型
- **WHEN** 使用者選擇需要 API key 的 Cloud 模型但尚未設定 key
- **THEN** 系統提示使用者輸入 API key，驗證成功後才完成切換

### Requirement: 模型設定持久化
系統 SHALL 將使用者的模型選擇儲存至 localStorage，應用程式重新載入後自動套用上次選擇。

#### Scenario: 持久化還原
- **WHEN** 使用者重新載入應用程式
- **THEN** 系統自動選取上次使用的模型
