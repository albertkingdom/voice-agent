# Voice Agent

即時語音對話應用：瀏覽器錄音 → WebSocket 串流 → 雲端或本地語音模型 → 串流播放回應，支援打斷（barge-in）與智慧模型路由。

## 架構圖

反映目前程式碼現況（含 smart model router / pre-routing classifier / tool registry）的分層架構圖：

[`docs/architecture.drawio.png`](docs/architecture.drawio.png)（可在 draw.io 開啟編輯，內嵌完整 XML）／[`docs/architecture.svg`](docs/architecture.svg)


## 技術亮點

- **雙路徑 Barge-in（打斷）語意**：OpenAI Realtime 走 semantic VAD + `conversation.item.truncate`，依前端回傳的實際播放位置（`audio_end_ms`）截斷模型端的對話歷史，做到「使用者聽到哪就截到哪」；GLM-4-Voice 是 turn-based 模型，改用後端 Silero VAD 偵測語音起訖，interrupt 時直接取消當前生成任務並清空 buffer。兩條路徑的 provider 抽象（`providers/base.py`）統一對外介面，但底層打斷語意本質不同。
- **Auto Model Router 健康檢查導向路由**：`router/auto_router.py` 在每次路由決策時對本地模型端點做 2 秒 timeout 的 health check，搭配 `provider-capability-registry` 做能力導向篩選（例如是否支援 tool call），在本地模型不可用時自動 fallback 到雲端 API，不需使用者手動切換。
- **Pre-routing Classifier**：語音進來後先用 Whisper ASR 轉錄，再用規則判斷本輪對話是否需要 function calling 能力，藉此在路由階段就篩掉不必要的高成本雲端呼叫，讓純聊天內容也能導向本地模型。
- **雙向 PCM 串流管線**：前端以 100ms PCM16 chunk 錄音／播放，後端依 provider 需求做 16kHz↔24kHz 即時重採樣，串接 WebSocket 自訂協議（`audio_chunk` / `barge_in` / `switch_model` / `end_stream`）維持低延遲雙工音訊流。
- **Provider 可插拔架構**：新增一個語音模型供應商只需實作 `VoiceProvider` ABC（`connect` / `send_audio` / `interrupt` / `disconnect` 與對應事件回呼），路由層與 WebSocket 層不需改動。

### 為什麼有些通訊用 WebSocket，有些用 SSE？

依「連續雙工」還是「一問一答」的對話模式決定：

| | 通訊方式 | 為什麼 |
|---|---|---|
| 前端 ↔ 後端、後端 ↔ OpenAI Realtime API | WebSocket（全雙工） | 使用者可能在模型還在說話時就開始講話（barge-in），需要雙向、隨時可插話的通道——伺服器隨時推播 `audio_chunk`，客戶端隨時送 interrupt / 新語音，兩個方向互不阻塞。OpenAI Realtime API 本身也是持續開一條 socket，靠 semantic VAD 即時偵測語音起訖並用 `conversation.item.truncate` 做細粒度打斷。 |
| 後端 ↔ glm-4-voice 服務 | HTTP SSE（單向串流） | GLM-4-Voice 是 turn-based 模型：後端已用 Silero VAD 把一段完整語音切好才送出（`voice_bridge.py` 的 `/v1/voice/chat` 一次吃一段完整音訊），是標準的「一個請求 → 一串連續回應」，不需要在生成過程中讓客戶端再送資料進來。SSE（`StreamingResponse`）足夠，也不必處理 WebSocket 的 handshake / 心跳 / 斷線重連。 |

因此 GLM-4-Voice 的 interrupt 只能取消整個請求（`providers/glm4_voice.py` 直接 cancel asyncio task、清空 buffer），無法像 OpenAI 那樣在同一通道內做細粒度截斷——這正是前面「雙路徑 Barge-in 語意」不同的根本原因。

### GLM-4-Voice 怎麼「打斷」模型講話？

因為 GLM-4-Voice 是一問一答、整段生成完才算一輪，沒辦法像 OpenAI 那樣精準對到「使用者聽到哪一秒」，做法比較直接、也比較粗暴：

1. **整段答案直接砍掉**：使用者一開口，後端就把「還在生成中的這次請求」整個取消，不管模型講到哪裡，剩下沒講完的內容就直接作廢，不會有任何補救或銜接。
2. **順便斷開跟模型服務的連線**：這次取消動作也會讓後端跟本地 GLM-4-Voice 服務之間的連線斷掉。GLM-4-Voice 那邊發現連線斷了，也會跟著停止繼續生成，不會浪費 GPU 資源繼續算一個沒人在聽的答案。
3. **這一輪對話當作沒發生過**：因為請求被取消，這輪問答不會被寫進對話紀錄，模型之後也不會記得自己講過這一段——不像 OpenAI 會保留「使用者聽到的部分」，GLM-4-Voice 是整個當作沒發生過，乾脆重新開始聽使用者接下來要說什麼。

簡單說：OpenAI 的打斷像是「精準剪輯」，剪到使用者實際聽到的那一刻；GLM-4-Voice 的打斷比較像「直接關掉錄音機重錄」，不保留剛剛講一半的內容。

## 專案結構

```
backend/     FastAPI WebSocket 伺服器、Provider Adapter、Silero VAD
frontend/    React + Vite 語音對話 UI
glm_voice/   本地 GLM-4-Voice 模型服務（voice_bridge SSE）
openspec/    規格文件（proposal / specs / design / tasks）
docker-compose.yml   所有服務（frontend、backend、本地模型）
```

### Backend (`backend/app`)

| 模組 | 說明 |
|------|------|
| `ws/voice.py` | `/ws/voice` WebSocket 入口 |
| `session/manager.py` | 對話 session、歷史、逾時管理 |
| `router/auto_router.py`, `router/capabilities.py` | Auto Model Router：健康檢查、能力導向路由 |
| `classifier/rules.py` | Pre-routing classifier（判斷是否需要 tool call） |
| `providers/` | `openai_realtime`、`glm4_voice`、`ultravox_stub` 等 Provider 實作（統一 `base.py` 介面） |
| `vad/silero.py` | Silero VAD（本地模型 turn 偵測用） |
| `asr/whisper_asr.py` | Pre-routing 用 ASR |
| `tools/` | Function calling 工具定義與執行（含 `web_search`） |
| `audio/utils.py` | PCM/採樣率轉換等音訊工具 |

### Frontend (`frontend/src`)

| 檔案 | 說明 |
|------|------|
| `hooks/useVoiceSocket.ts` | WebSocket 連線與訊息協議 |
| `audio/AudioRecorder.ts` | 麥克風錄音、PCM16 chunk 產生 |
| `audio/AudioQueue.ts` | 串流音訊排隊播放 |
| `components/VoiceSession.tsx` | 對話主流程 UI |
| `components/ModelSelector.tsx` | Auto / OpenAI / GLM-4-Voice 模型切換 |
| `components/Waveform.tsx` | 錄音波形視覺化 |

## LLM 可用工具（Function Calling）

定義於 `backend/app/tools/definitions.py`，執行邏輯在 `backend/app/tools/executor.py`：

| 工具 | 參數 | 說明 | 實作方式 |
|------|------|------|----------|
| `get_weather` | `city` (string) | 查詢城市目前天氣 | 呼叫 [wttr.in](https://wttr.in)（`format=j1`），回傳溫度、體感溫度、天氣狀況、濕度、風速 |
| `web_search` | `query` (string) | 即時網路搜尋 | 呼叫 Brave Search API（需 `BRAVE_SEARCH_API_KEY`），回傳前 5 筆結果的標題/摘要/URL |

> 目前僅 OpenAI Realtime Provider 有串接 tool calling；是否啟用由 Pre-routing Classifier 判斷本輪對話是否需要 tool call 後再路由決定。

## GLM-4-Voice 模型架構

跑在**本地**（`glm_voice/` docker-compose service，`profile: local-model`，需 NVIDIA GPU）。權重首次啟動時透過 `huggingface_hub.snapshot_download()` 下載並快取到 `HF_CACHE_DIR`（預設 `./models/huggingface`），之後推論完全在本地 GPU 上執行，不會呼叫任何雲端 LLM API。

GLM-4-Voice 是端到端的語音-文字聯合模型，**理解語音內容不需要先轉成文字**：

```
麥克風音訊
    │
    ▼
┌─────────────────────────────┐
│ Speech Tokenizer              │  WhisperVQEncoder（監督式訓練）
│ extract_speech_token()        │  → 把音訊離散化成「語音 token」序列
└──────────────┬────────────────┘   <|audio_0|> <|audio_1|> ...
               │
               ▼
┌─────────────────────────────┐
│ GLM-4-9B backbone（擴充詞表） │  文字 token 與語音 token 共用同一個
│ 直接對語音 token 做 next-token│  embedding 空間，混合訓練，交錯輸出
│ prediction                    │  文字/語音 token
└──────────────┬────────────────┘
               │ 輸出：混合的文字 token + 語音 token
               ▼
┌─────────────────────────────┐
│ Audio Decoder (flow + HiFT)   │  flow-matching + vocoder
│ token2wav()                   │  → 把語音 token 轉回 22050Hz 波形
└─────────────────────────────┘
```

- **語音 token ≠ 文字轉錄**：`voice_bridge.py` 呼叫 `extract_speech_token()`（`WhisperVQEncoder`）產生的是向量量化後的離散語音 token，不是文字。這些 token 在訓練階段用 ASR 監督 loss 對齊語意，但推論時直接以語音 token 序列餵給 GLM backbone，理解過程是隱式的（模型對 token 做 attention），沒有「先 ASR 轉文字、再讓 LLM 讀文字」這個中間步驟。
- **輸出也是混合模態**：`_AudioTokenStreamer.put()` 逐 token 判斷是語音 token 還是文字 token，語音 token 即時送進 decoder 合成音訊串流播放，文字 token 累積到生成結束後一次解碼，寫入對話歷史（`done` event 的 `text` 欄位）。
- **與專案自己的 `asr/whisper_asr.py` 無關**：專案另外用 OpenAI Whisper REST API 做 Pre-routing Classifier（路由前判斷需不需要 tool call），這是路由層自己加的前處理，跟 GLM-4-Voice 內部理解語音的機制是兩回事。

### 三包權重，只有 backbone 量化

`THUDM/glm-4-voice-tokenizer`、`THUDM/glm-4-voice-9b`、`THUDM/glm-4-voice-decoder` 是三個**架構不同、各自獨立訓練**的模型，不是同一份權重的分片（一般 LLM 因檔案過大切成 `model-0000X-of-0000Y.safetensors` 才是單純的儲存分片，拼起來仍是同一個模型）。三者各自用不同的 class 載入（`WhisperVQEncoder` / `AutoModel` / `AudioDecoder`），也各自獨立訓練。其中**只有 9B backbone 套用 NF4 4-bit 量化**（`BitsAndBytesConfig(load_in_4bit=True)`）——因為單張 24GiB GPU 裝不下 FP16 版本；tokenizer 和 decoder 相對小，維持原始精度。

### backbone 本身也是一個可獨立使用的文字 LLM

GLM-4-9B backbone 是從一般文字 LLM **GLM-4-9B** 初始化、再用語音-文字交錯資料微調而來，文字 token 與語音 token 共用同一個 embedding 空間。理論上餵給它純文字 prompt（不帶任何 `<|audio_x|>` token），它就是一般的文字對話模型。

這個專案的 `_build_prompt()`（`voice_bridge.py`）其實已經半用到這個特性：**對話歷史（`history`）全部是純文字**，只有「當前這一輪」使用者輸入才是語音 token，兩者混在同一個 sequence 裡讓 backbone 一起做 next-token prediction——backbone 本來就得同時具備讀純文字歷史、理解當前語音輸入的能力。不過目前 `/v1/voice/chat` 這個唯一入口永遠要求 `audio_b64`，沒有暴露「純文字對話」的 endpoint，架構上可行但目前程式碼沒有這樣用它。

> 語音-文字聯合微調常見會讓純文字能力有一定程度的退化（訓練資料重心偏向語音任務），確切退化幅度沒有查證官方 benchmark 數字，這裡不下定論。

## 開發環境

- Backend 開發使用 **devcontainer**（VS Code "Reopen in Container"），容器內已具備完整 LSP / Ruff lint / autocomplete
- 不使用 venv 或 conda，容器是唯一的 Python 環境
- 本地模型推論伺服器（GLM-4-Voice）為獨立 Docker Compose service，走 `local-model` profile

### 啟動

```bash
cp .env.example .env   # 填入 OPENAI_API_KEY 等變數

# 僅雲端模型（不含本地 GLM-4-Voice）
docker compose up frontend backend

# 含本地模型
docker compose --profile local-model up
```

- Frontend: http://localhost:5173
- Backend: http://localhost:8080

## 規格文件（openspec/specs）

- `voice-conversation-session` — 對話 session 生命週期
- `audio-capture` / `audio-response-playback` — 錄音與播放
- `barge-in-detection` — 打斷偵測
- `auto-model-router` / `provider-capability-registry` — 智慧模型路由
- `pre-routing-classifier` — 路由前 ASR + 分類
- `backend-tool-registry` — Function calling 工具註冊
- `multimodal-model-backend` — 多模態模型後端
- `model-selector` — 前端模型選擇 UI

已完成的變更歷史見 `openspec/changes/archive/`。

## Git Commit 規範

見 [`CLAUDE.md`](CLAUDE.md)：`<type>: <description>`（feat/fix/refactor/docs/test/chore），英文撰寫，不得提及任何 AI/語言模型名稱，不加 Co-Authored-By。
