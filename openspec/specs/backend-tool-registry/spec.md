### Requirement: 工具以 Python module 集中定義
系統 SHALL 在 `backend/app/tools/definitions.py` 以 `TOOLS: list[dict]` 定義所有可用工具，格式符合 OpenAI function calling schema。新增工具只需在此檔案追加項目，不需修改其他模組。

#### Scenario: 新增一個工具
- **WHEN** 開發者在 `TOOLS` list 追加一個符合 OpenAI function schema 的 dict
- **THEN** 該工具在下次需要 tool call 的請求中自動傳給 Cloud provider，不需修改 router 或 session 邏輯

#### Scenario: 工具定義格式錯誤
- **WHEN** `TOOLS` 內有項目缺少必要欄位（`type`、`name`、`parameters`）
- **THEN** 後端啟動時 SHALL 記錄 warning，並在該工具不符合格式時將其排除，不影響其餘工具運作

### Requirement: 分類需要 tool call 時載入全部工具
系統 SHALL 在 `RequiredCapabilities(tool_call=True)` 時，將 `TOOLS` 全部載入並設定至 `SessionConfig.tools`，傳給 Cloud provider。分類結果為 `tool_call=False` 時，`SessionConfig.tools` 為空 list，不傳工具給任何 provider。

#### Scenario: 需要 tool call 的請求
- **WHEN** 分類器回傳 `RequiredCapabilities(tool_call=True)`
- **THEN** `SessionConfig.tools` 被設定為 `TOOLS` 的完整內容，並傳給 `OpenAIRealtimeProvider`

#### Scenario: 不需要 tool call 的請求
- **WHEN** 分類器回傳 `RequiredCapabilities(tool_call=False)`
- **THEN** `SessionConfig.tools` 為 `[]`，provider 不收到任何工具定義

### Requirement: SessionConfig 支援 tools 欄位
`SessionConfig` dataclass SHALL 新增 `tools: list[dict]` 欄位，預設為空 list。

#### Scenario: 預設無工具
- **WHEN** 建立 `SessionConfig` 時未傳入 `tools`
- **THEN** `tools` 預設為 `[]`，不影響現有不使用工具的 session

### Requirement: OpenAI Realtime Provider 傳入工具
`OpenAIRealtimeProvider.connect()` SHALL 在建立 session 時，若 `session_config.tools` 非空，將工具清單帶入 OpenAI Realtime session 設定。

#### Scenario: 帶工具建立 session
- **WHEN** `session_config.tools` 非空
- **THEN** `OpenAIRealtimeProvider` 在 session 初始化訊息中包含 `tools` 欄位

#### Scenario: 不帶工具建立 session
- **WHEN** `session_config.tools` 為空 list
- **THEN** `OpenAIRealtimeProvider` 不在 session 初始化訊息中加入 `tools` 欄位

### Requirement: OpenAI Realtime Provider 執行 tool call
`OpenAIRealtimeProvider` SHALL 在收到 OpenAI 的 function call 事件時，自動執行對應工具並將結果送回 OpenAI，觸發後續語音回應。

所有工具實作集中在 `backend/app/tools/executor.py`，以 `execute(name, arguments) -> str` 介面提供，回傳 JSON 字串。`get_weather` 呼叫 wttr.in（免費、無 API key）；`web_search` 呼叫 Brave Search API（需設定 `BRAVE_SEARCH_API_KEY`，免費 2000 queries/月）。新增工具只需在 `definitions.py` 加定義、在 `executor.py` 加對應函式。

#### Scenario: OpenAI 發出 function call
- **WHEN** OpenAI Realtime API 回傳 `response.function_call_arguments.done` 事件
- **THEN** Provider 呼叫 `executor.execute(name, args)`，以 `conversation.item.create` 送回結果，並以 `response.create` 觸發 OpenAI 繼續生成語音回應

#### Scenario: 工具執行失敗
- **WHEN** `executor.execute()` 拋出例外
- **THEN** Provider 回傳 `{"error": "..."}` JSON 給 OpenAI，讓模型用語言告知使用者，不拋出例外至上層

#### Scenario: 不帶工具的 session 收到 function call
- **WHEN** session 未設定任何工具但 OpenAI 仍發出 function call（理論上不應發生）
- **THEN** Provider 嘗試執行；若 name 未知，`executor` 回傳 `{"error": "Unknown tool: name"}`
