### Requirement: 語音轉文字前置步驟
系統 SHALL 在路由決策前，對 VAD 偵測到的完整語音片段執行前置 ASR，取得 transcript 供分類器使用。前置 ASR 的實作（本地 / Cloud）不在本 spec 規範範圍內。

#### Scenario: VAD end-of-speech 後觸發前置 ASR
- **WHEN** VAD 偵測到使用者停止說話
- **THEN** 系統將累積的 PCM16 audio 送往前置 ASR，取得 transcript 文字

#### Scenario: 前置 ASR 失敗
- **WHEN** 前置 ASR 拋出例外或逾時
- **THEN** 系統以空字串作為 transcript，繼續進行分類（分類器將降級至 fallback 行為）

### Requirement: 請求能力分類

The system SHALL determine the capabilities required for the current turn from the transcript text and return a `RequiredCapabilities` result for the router. The classification SHALL delegate to the `embedding-classifier` capability as the primary logic; the keyword rule set is retained only as the embedding classifier's internal low-confidence fallback. Threshold values and fallback details are specified in the `embedding-classifier` capability spec and SHALL NOT be duplicated here.

#### Scenario: Classification delegates to embedding classifier

- **WHEN** a transcript is passed to `classify()`
- **THEN** the result is produced by the `embedding-classifier` capability
- **AND** the return type remains `RequiredCapabilities`, so the router call site is unchanged

#### Scenario: 分類器發生例外

- **WHEN** the classifier raises any exception (model load failure, encode error, missing weights)
- **THEN** the system returns `RequiredCapabilities(tool_call=True)` as a safe fallback

### Requirement: 分類結果供 Router 使用
系統 SHALL 將 `RequiredCapabilities` 傳遞給 `AutoModelRouter`，在 capability filter 步驟使用。分類與路由為同步串行執行，分類完成後才進行路由。

#### Scenario: 分類結果傳入 router
- **WHEN** 分類完成並取得 `RequiredCapabilities`
- **THEN** `AutoModelRouter.resolve(required=RequiredCapabilities(...))` 被呼叫，router 依此過濾 provider
