## ADDED Requirements

### Requirement: 語音轉文字前置步驟
系統 SHALL 在路由決策前，對 VAD 偵測到的完整語音片段執行前置 ASR，取得 transcript 供分類器使用。前置 ASR 的實作（本地 / Cloud）不在本 spec 規範範圍內。

#### Scenario: VAD end-of-speech 後觸發前置 ASR
- **WHEN** VAD 偵測到使用者停止說話
- **THEN** 系統將累積的 PCM16 audio 送往前置 ASR，取得 transcript 文字

#### Scenario: 前置 ASR 失敗
- **WHEN** 前置 ASR 拋出例外或逾時
- **THEN** 系統以空字串作為 transcript，繼續進行分類（分類器將降級至 fallback 行為）

### Requirement: 請求能力分類
系統 SHALL 依據 transcript 文字判斷本輪請求所需的能力，輸出 `RequiredCapabilities` 結果供 router 使用。

#### Scenario: 分類為需要 tool call
- **WHEN** transcript 內容被判斷為需要呼叫外部工具（如查詢、計算、搜尋）
- **THEN** 分類器回傳 `RequiredCapabilities(tool_call=True)`

#### Scenario: 分類為不需要 tool call
- **WHEN** transcript 內容被判斷為一般對話或問答
- **THEN** 分類器回傳 `RequiredCapabilities(tool_call=False)`

#### Scenario: 分類器發生例外
- **WHEN** 分類器拋出例外（ASR 結果異常、模型呼叫失敗等）
- **THEN** 系統回傳 `RequiredCapabilities(tool_call=True)` 作為安全 fallback，強制路由至 Cloud

### Requirement: 分類結果供 Router 使用
系統 SHALL 將 `RequiredCapabilities` 傳遞給 `AutoModelRouter`，在 capability filter 步驟使用。分類與路由為同步串行執行，分類完成後才進行路由。

#### Scenario: 分類結果傳入 router
- **WHEN** 分類完成並取得 `RequiredCapabilities`
- **THEN** `AutoModelRouter.resolve(required=RequiredCapabilities(...))` 被呼叫，router 依此過濾 provider
