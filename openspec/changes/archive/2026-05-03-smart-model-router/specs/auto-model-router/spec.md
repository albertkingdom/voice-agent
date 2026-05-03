## MODIFIED Requirements

### Requirement: Auto 模式路由決策
系統 SHALL 在使用者選擇 Auto 模式時，依照以下優先順序自動選擇模型：
1. Capability filter：排除不具備所需能力的 provider
2. 剩餘 candidate 中，本地模型服務健康（health check 通過）→ 優先使用本地模型
3. 本地模型不可用但 Cloud API key 已設定 → 使用 Cloud API
4. 兩者皆不可用 → 回傳錯誤，提示使用者設定

#### Scenario: 請求需要 tool call，本地模型不支援
- **WHEN** `RequiredCapabilities(tool_call=True)` 且本地 provider 不具備 `tool_call` 能力
- **THEN** 系統跳過本地 provider，直接路由至支援 tool call 的 Cloud provider

#### Scenario: 請求不需要 tool call，本地模型可用
- **WHEN** `RequiredCapabilities(tool_call=False)` 且本地模型 health check 回應正常
- **THEN** 系統自動路由至本地模型並建立 session（行為與原本相同）

#### Scenario: 請求不需要 tool call，本地模型不可用，Cloud API 可用
- **WHEN** `RequiredCapabilities(tool_call=False)` 且本地模型 health check 失敗且 Cloud API key 已設定
- **THEN** 系統自動路由至 Cloud API 並建立 session，前端顯示「已切換至 Cloud 模型」提示

#### Scenario: 兩者皆不可用
- **WHEN** capability filter 後無任何可用 provider
- **THEN** 系統回傳錯誤，前端提示使用者啟動本地模型服務或設定 API key
