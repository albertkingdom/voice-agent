### Requirement: Auto 模式路由決策
系統 SHALL 在使用者選擇 Auto 模式時，依照以下優先順序自動選擇模型：
1. Capability filter：排除不具備所需能力的 provider
2. 剩餘 candidate 中，本地模型服務健康（health check 通過）→ 優先使用本地模型
3. 本地模型不可用但 Cloud API key 已設定 → 使用 Cloud API
4. 兩者皆不可用 → 回傳錯誤，提示使用者設定

#### Scenario: 本地模型可用
- **WHEN** 使用者選擇 Auto 且本地模型 health check 回應正常
- **THEN** 系統自動路由至本地模型並建立 session

#### Scenario: 本地模型不可用，Cloud API 可用
- **WHEN** 本地模型 health check 失敗且 Cloud API key 已設定
- **THEN** 系統自動路由至 Cloud API 並建立 session，前端顯示「已切換至 Cloud 模型」提示

#### Scenario: 兩者皆不可用
- **WHEN** capability filter 後無任何可用 provider
- **THEN** 系統回傳錯誤，前端提示使用者啟動本地模型服務或設定 API key

#### Scenario: 請求需要 tool call，本地模型不支援
- **WHEN** `RequiredCapabilities(tool_call=True)` 且本地 provider 不具備 `tool_call` 能力
- **THEN** 系統跳過本地 provider，直接路由至支援 tool call 的 Cloud provider

#### Scenario: 請求不需要 tool call，本地模型可用
- **WHEN** `RequiredCapabilities(tool_call=False)` 且本地模型 health check 回應正常
- **THEN** 系統自動路由至本地模型並建立 session（行為與原本相同）

### Requirement: 本地模型健康檢查
系統 SHALL 在 Auto 路由決策前對本地模型 endpoint 進行 health check，逾時時間為 2 秒。

#### Scenario: Health check 通過
- **WHEN** 本地模型 endpoint 在 2 秒內回應
- **THEN** 視為本地模型可用，進行路由

#### Scenario: Health check 逾時
- **WHEN** 本地模型 endpoint 未在 2 秒內回應
- **THEN** 視為本地模型不可用，嘗試 Cloud API fallback

### Requirement: Auto 路由結果透明化
系統 SHALL 在 Auto 模式下路由完成後，於前端顯示實際使用的模型名稱，讓使用者知道當前對話使用的是哪個模型。

#### Scenario: 顯示實際模型
- **WHEN** Auto 模式路由完成並建立 session
- **THEN** 前端模型選擇器顯示「Auto → [實際模型名稱]」

### Requirement: Auto 模式偏好設定
系統 SHALL 允許使用者在設定中調整 Auto 模式的偏好，可設為「偏好本地」（預設）或「偏好 Cloud」。

#### Scenario: 偏好 Cloud 設定
- **WHEN** 使用者將 Auto 偏好設為「偏好 Cloud」且 Cloud API key 有效
- **THEN** 系統優先路由至 Cloud API，本地模型作為 fallback
