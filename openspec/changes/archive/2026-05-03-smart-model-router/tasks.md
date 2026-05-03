## 1. Provider Capability Registry

- [x] 1.1 在 `backend/app/providers/base.py` 定義 `Capability` 常數類別（`TOOL_CALL = "tool_call"` 等）
- [x] 1.2 在 `VoiceProvider` base class 加入 `capabilities: frozenset[str] = frozenset()` class 屬性
- [x] 1.3 在 `GLM4VoiceProvider` 宣告 `capabilities = frozenset()`（不支援 tool call）
- [x] 1.4 在 `OpenAIRealtimeProvider` 宣告 `capabilities = frozenset({Capability.TOOL_CALL})`
- [x] 1.5 在 `backend/app/providers/registry.py` 新增 `filter_by_capabilities(required: frozenset[str]) -> list[str]` 查詢函式

## 2. Backend Tool Registry

- [x] 2.1 新增 `backend/app/tools/definitions.py`，定義 `TOOLS: list[dict]`，加入初始範例工具（格式符合 OpenAI function calling schema）
- [x] 2.2 在 `SessionConfig`（`base.py`）新增 `tools: list[dict] = field(default_factory=list)`
- [x] 2.3 修改 `OpenAIRealtimeProvider.connect()`：`session_config.tools` 非空時將工具帶入 session 初始化訊息
- [x] 2.4 新增 `backend/app/tools/executor.py`：`execute(name, arguments) -> str` 介面，`get_weather` / `web_search` stub 實作
- [x] 2.5 在 `OpenAIRealtimeProvider._handle_event()` 處理 `response.output_item.added`（function_call type）、`response.function_call_arguments.delta`、`response.function_call_arguments.done`，執行工具並送回結果觸發繼續生成

## 3. RequiredCapabilities Dataclass

- [x] 3.1 在 `backend/app/router/` 新增 `capabilities.py`，定義 `RequiredCapabilities` dataclass（`tool_call: bool = False`）

## 3. Pre-routing Classifier

- [x] 3.1 新增 `backend/app/classifier/` 模組，定義 `classify(transcript: str) -> RequiredCapabilities` 介面
- [x] 3.2 實作初版規則分類器：以關鍵字清單（查詢、搜尋、計算、幫我找等）判斷是否需要 tool call
- [x] 3.3 分類器例外時回傳 `RequiredCapabilities(tool_call=True)`（安全 fallback）

## 4. 前置 ASR

- [x] 4.1 新增 `backend/app/asr/` 模組，定義 `transcribe(audio_pcm16: bytes) -> str` 介面
- [x] 4.2 實作初版 ASR（選型：faster-whisper tiny 本地推理或 OpenAI Whisper API），在 `.env.example` 新增對應設定
- [x] 4.3 ASR 失敗時回傳空字串，不拋出例外

## 5. AutoModelRouter 整合

- [x] 5.1 修改 `AutoModelRouter.resolve()` 簽名加入 `required: RequiredCapabilities` 參數
- [x] 5.2 在健康檢查前加入 capability filter：呼叫 `registry.filter_by_capabilities()`，排除不符合的 provider
- [x] 5.3 若 capability filter 後無任何 candidate，直接回傳 `("error", "no capable provider")`
- [x] 5.4 更新現有的 `prefer_cloud` / `prefer_local` / `auto` 分支，在 filtered candidates 範圍內運作
- [x] 5.5 `prefer_local` 模式下，若本地 provider 不具備所需 capability，自動 fallback 至 Cloud（capability 需求優先於 preference）

## 7. Voice Session 整合

- [x] 7.1 修改 `backend/app/ws/voice.py`：VAD end-of-speech 後先呼叫前置 ASR，再呼叫 classifier
- [x] 7.2 `RequiredCapabilities(tool_call=True)` 時，從 `TOOLS` 載入工具並設定至 `SessionConfig.tools`
- [x] 7.3 將 `RequiredCapabilities` 傳入 `AutoModelRouter.resolve(required=...)`
- [x] 7.4 前置 ASR 與 classifier 的執行不阻塞 audio 接收（audio buffer 持續累積）
- [x] 7.5 Auto 模式改為 "routing" 狀態：`start_session` 時不立即啟動 provider，音頻僅緩衝；EOS 後完成 ASR+classify+route 再啟動 provider 並 replay buffer，確保當前輪即被正確 provider 處理

## 8. 測試與驗證

- [x] 8.1 為 `filter_by_capabilities` 新增單元測試（空需求、有需求、無 candidate 三種情況）
- [x] 8.2 為規則分類器新增單元測試（需要 tool call 的關鍵字、一般對話、例外 fallback）
- [x] 8.3 為 `OpenAIRealtimeProvider.connect()` 新增測試：tools 非空時 session 訊息包含 tools 欄位
- [x] 8.4 手動整合測試：說「幫我查天氣」→ 確認路由至 Cloud 且帶工具；說「你好」→ 確認路由至本地且無工具
- [x] 8.5 實作 `web_search` 工具：Brave Search API（`BRAVE_SEARCH_API_KEY`），回傳 top-5 結果；key 未設定時回傳 error JSON 不中斷流程
- [x] 8.6 手動整合測試：說「幫我搜尋中華職棒賽程」→ 確認路由至 Cloud、呼叫 web_search、OpenAI 以語音回應搜尋結果
