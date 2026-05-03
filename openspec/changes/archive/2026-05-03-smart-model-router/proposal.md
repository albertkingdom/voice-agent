## Why

目前 Auto 路由只依賴本地模型的**服務是否存活**來決策，無法感知模型的**能力邊界**。例如 GLM-4-Voice 不支援 tool call，若請求需要 function calling 卻被路由到本地模型，會靜默失敗。隨著語音 agent 加入工具呼叫能力，需要一個能在路由前判斷請求所需能力、並選擇有對應能力的 provider 的機制。

## What Changes

- 新增 **pre-routing classifier**：在路由決策前，先將使用者語音轉為文字，由分類器判斷此輪請求是否需要 tool call
- 新增 **capability registry**：每個 provider 聲明自身支援的能力集合（tool call、streaming 等）
- 修改 **auto-model-router** 路由流程：健康檢查之前加入 capability filter，排除不具備所需能力的 provider
- 需要 tool call 的請求強制路由至支援 tool call 的 provider（目前為 Cloud），不論本地模型是否健康

## Capabilities

### New Capabilities

- `provider-capability-registry`：定義 provider capability 宣告介面，以及查詢哪些 provider 支援特定能力的機制
- `pre-routing-classifier`：語音輸入的前置分類步驟，將 audio 轉為文字後，判斷本輪請求所需的能力（如 tool call），輸出供 router 使用；分類器的具體實作留給 design 階段決定
- `backend-tool-registry`：後端統一定義可用工具（Python module，OpenAI function calling 格式）；分類器判斷需要 tool call 時，將全部工具載入並透過 `SessionConfig.tools` 傳給 Cloud provider

### Modified Capabilities

- `auto-model-router`：路由決策流程新增兩個前置步驟：(1) pre-routing classifier 判斷所需能力，(2) capability filter 排除不支援所需能力的 provider；其餘服務存活檢查邏輯不變

## Impact

- `backend/app/providers/base.py`：新增 `capabilities` 屬性至 `VoiceProvider`
- `backend/app/providers/glm4_voice.py`、`openai_realtime.py`：各自聲明 capability set
- `backend/app/router/auto_router.py`：加入 classifier 呼叫與 capability filter 邏輯
- `backend/app/ws/voice.py`：audio chunk 需先送往 classifier pipeline，再決定 provider
- 新增分類器模組（路徑與實作細節由 design 決定）
- 新增 `backend/app/tools/definitions.py`：工具定義，格式符合 OpenAI function calling schema
- `backend/app/providers/base.py`：`SessionConfig` 新增 `tools: list[dict]` 欄位
- `backend/app/providers/openai_realtime.py`：`connect()` 時將 `session_config.tools` 帶入 session 初始化
