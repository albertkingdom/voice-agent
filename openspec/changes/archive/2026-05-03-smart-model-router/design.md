## Context

目前 `AutoModelRouter.resolve()` 只做服務存活檢查（health check），不知道各 provider 支援哪些能力。`VoiceProvider` base class 也沒有 capability 宣告介面。GLM-4-Voice 不支援 tool call（已確認），但 router 無從得知，若未來加入 tool call 功能會靜默失敗。

新的路由流程在健康檢查前加入兩個步驟：
1. **Pre-routing classifier**：將 audio 轉文字後，判斷本輪是否需要 tool call
2. **Capability filter**：依分類結果排除不具備所需能力的 provider

## Goals / Non-Goals

**Goals:**
- Provider 能宣告自身支援的能力集合
- 路由前先分類請求所需能力
- 需要 tool call 的請求強制路由至支援 tool call 的 provider
- 分類失敗時安全降級（fallback 至 Cloud）

**Non-Goals:**
- 分類器的具體實作（規則 / LLM / 混合）— 由實作階段決定
- 動態新增 tool call 能力至 GLM-4-Voice
- 多個 tool call capable provider 之間的負載均衡

## Decisions

### D1：Capability 以 frozenset[str] 宣告於 VoiceProvider

在 `VoiceProvider` 加入 class-level `capabilities: frozenset[str] = frozenset()`。各 provider subclass override 此屬性。

**為何不用 Protocol / enum？** frozenset[str] 最輕量，不需要引入額外 ABC 或枚舉層，且 capability 字串可在 registry 中集中定義為常數（`TOOL_CALL = "tool_call"`），避免散落的魔術字串。

### D2：Classifier 輸出 `RequiredCapabilities` dataclass

```python
@dataclass
class RequiredCapabilities:
    tool_call: bool = False
    # 未來可擴充：streaming、vision 等
```

Classifier 模組的介面固定為 `async def classify(transcript: str) -> RequiredCapabilities`，實作可以是規則、LLM 呼叫或混合，對 router 透明。

### D3：Transcript 來源——ASR 前置步驟

Pre-routing classifier 需要文字輸入。VAD 偵測到 end-of-speech 後，先將 audio 送至輕量 ASR 取得 transcript，再送 classifier。ASR 的具體實作（Whisper tiny、faster-whisper 等）留給實作階段，介面為 `async def transcribe(audio_pcm16: bytes) -> str`。

GLM-4-Voice 本身也會做 ASR，但其 transcript 在回應完成後才回傳，無法用於前置分類，因此需要獨立的前置 ASR。

### D4：Capability filter 在健康檢查之前

路由流程：
```
RequiredCapabilities
  → capability filter（排除不符合的 provider）
  → 剩餘 candidates 做 prefer_local/prefer_cloud/auto 健康檢查
  → 選出 provider
```

若 capability filter 後無任何 candidate，直接回傳 error，不進行健康檢查。

### D5：Classifier 失敗時 fallback 至 Cloud

若 ASR 或 classifier 拋出例外，`RequiredCapabilities` 預設 `tool_call=True`，強制路由至 Cloud。寧可多付 Cloud 費用，不因分類錯誤而靜默失敗。

## Risks / Trade-offs

- **延遲增加**：每輪請求多一次 ASR + 分類，預估 +100~400ms（取決於 ASR 實作）。初版可先用規則分類器（零額外 LLM 呼叫）降低延遲影響。
  → Mitigation：ASR 與 classifier 可與 provider 連線並行啟動

- **ASR 誤轉文字**：口音、背景噪音導致 transcript 不準，分類器可能誤判。
  → Mitigation：classifier fallback 至 Cloud（D5）確保功能正確性，只是成本略高

- **重複 ASR**：GLM-4-Voice 自己也做一次 ASR，前置 ASR 是重複計算。
  → 接受此 trade-off；未來若 GLM-4-Voice 能提前回傳 partial transcript 可優化

## Open Questions

- 前置 ASR 實作選型（Whisper tiny local vs. Cloud STT API）需在實作前確認延遲預算 → **已決定：OpenAI Whisper API**
- Classifier 初版是否用純規則（關鍵字匹配），或直接用輕量 LLM？ → **已決定：規則分類器（關鍵字匹配）**

## Implementation Notes（實作後補充）

### N1：Routing 只在首輪觸發，session 期間不切換回本地

Auto 模式下，`_routing_state` 從 `"routing"` 切到 `"active"` 後，後續每輪 audio 直接送至已選定的 provider，**不再重新 ASR + classify**。

**決策**：第一輪 EOS 後的路由結果決定整個 session 的 provider。一旦切至 Cloud，後續閒聊也留在 Cloud。

**Rationale**：避免 per-turn provider 切換帶來的連線重建延遲與 session 狀態遺失。接受「用戶問完工具類問題後繼續聊天仍留在 Cloud」的成本。

**Future work**：若需節省 Cloud 費用，可在 `"active"` 狀態也跑 routing VAD，連續 N 輪無 tool call 後自動切回本地。

### N2：prefer_local 模式下 capability 需求優先於 preference

`MODEL_PREFERENCE=prefer_local` 時，若所需 capability（如 `tool_call`）本地 provider 不支援，自動 fallback 至 Cloud，而非回傳 error。Capability 需求視為硬性限制，routing preference 視為軟性偏好。

### N3：Tool 實作選型

`backend/app/tools/executor.py`：

- `get_weather`：呼叫 wttr.in（免費、無 API key）
- `web_search`：呼叫 Brave Search API（免費 2000 queries/月，需設定 `BRAVE_SEARCH_API_KEY`）。若 key 未設定，回傳 error JSON，OpenAI 會以語言告知用戶，不拋出例外。

新增工具只需在 `definitions.py` 追加定義、在 `executor.py` 加對應函式，不需修改 router 或 session 邏輯。
