## Context

本專案建立一個多模態語音對話 app，前端錄製並串流音訊，後端透過 Provider Adapter 層將音訊交給多模態模型處理，再將模型生成的音訊串流回前端播放。核心差異點在於不使用 STT/TTS 管線，而是讓模型直接處理音訊 I/O。

參考：proposal.md（動機與需求）、specs/**（各 capability 規格）

## 版本紀錄

| 版本 | 日期 | 更新說明 |
|------|------|---------|
| 0.3.0 | 2026-05-01 | 標註各 provider 實作狀態（OpenAI / GLM-4-Voice 已實作；Gemini / Moshi / Ultravox 為 deferred） |
| 0.2.0 | 2026-05-01 | 本地模型方案改為 GLM-4-Voice（取代 Qwen2.5-Omni，原因見 `local-model-findings.md`） |
| 0.1.0 | 2026-04-25 | 初版設計：規劃支援 OpenAI / Gemini / Moshi / Qwen-Omni |

## Provider 實作狀態（截至 0.3.0）

| Provider | 狀態 | 備註 |
|----------|------|------|
| OpenAI Realtime | ✅ 已實作 | `openai_realtime.py`，含 server-side VAD、barge-in、history replay |
| GLM-4-Voice 9B (local) | ✅ 已實作 | `glm4_voice.py` + `glm_voice/voice_bridge.py`（SSE）；含 reference audio、warmup、noise guard |
| Auto Router | ✅ 已實作 | `auto_router.py`，依本地健康狀態 + 偏好設定路由 |
| Ultravox | 🟡 stub | `ultravox_stub.py` 預留 ABC 實作位置；MVP 不啟用 |
| Gemini Live | ⏸ deferred | 設計章節保留作未來擴充參考；尚未建立 `gemini_live.py` |
| Moshi | ⏸ deferred | 設計章節保留作未來擴充參考；尚未建立 provider |
| Qwen2.5-Omni | ❌ 已放棄 | vLLM-Omni 三階段在單張 24 GiB GPU 配置失敗，詳見 `local-model-findings.md` |

> 下方 Decisions / Audio 格式 / Barge-in 表格中提及 Gemini / Ultravox / Moshi 為**設計階段保留**，描述未來實作該 provider 時應遵循的規格，不代表目前 codebase 已存在對應 class。

---

## Goals / Non-Goals

**Goals:**
- 實作可運行的 end-to-end 語音對話原型，支援 OpenAI Realtime、Gemini Live、Ultravox、Moshi
- Provider Adapter 架構讓模型切換不影響前後端核心邏輯
- 前端具備獨特視覺設計，以音訊視覺化為核心互動焦點

**Non-Goals:**
- 使用者帳號系統、對話歷史持久化至資料庫
- 行動原生 app（iOS/Android）
- 超過 5 個 provider 的支援
- 生產環境部署（本次為原型）

---

## Decisions

### 1. 後端框架：FastAPI（Python）

**選擇**：FastAPI + `uvicorn`，使用原生 `asyncio` WebSocket。

**理由**：Python 生態對 ML / audio 處理支援最好（`numpy`、`soundfile`、`librosa`），且 FastAPI 的 async WebSocket 足以應付原型需求。

**捨棄方案**：Node.js（音訊處理套件不成熟）、Go（Provider SDK 支援少）。

---

### 開發環境：全 Docker 化

所有服務（backend、frontend、glm-4-voice）均透過 `docker compose` 啟動，不需在本機安裝 Python 或 Node.js：

```bash
# 僅 Cloud provider（不需 GPU）
docker compose up

# 含本地模型（需 NVIDIA GPU ~12GB VRAM）
docker compose --profile local-model up
```

| Service | Image | Port |
|---------|-------|------|
| `frontend` | `node:20-alpine` | 5173 |
| `backend` | 自建（`backend/Dockerfile`） | 8080 |
| `glm-4-voice` | 自建（`glm_voice/Dockerfile`） | 8001 |

前端透過 `BACKEND_URL` / `BACKEND_WS_URL` 環境變數指向 `backend:8000`（Docker 內部網路），省去 WSL 的 Node.js 安裝問題。

---

### 2. 前端框架：React + Vite

**選擇**：React 18 + Vite，使用 Web Audio API 直接操作音訊。

**理由**：複雜音訊狀態（錄音中/播放中/barge-in/等待）適合 React 的狀態管理；Vite 提供快速的開發體驗。

**捨棄方案**：原生 Web Components（狀態管理繁瑣）、Next.js（SSR 對即時音訊無益）。

---

### 3. 音訊格式：PCM16 / 16kHz / mono 作為內部標準

**選擇**：前後端之間統一傳輸 PCM16（16-bit, 16kHz, mono），各 Provider Adapter 負責轉換至目標格式。

**理由**：所有支援的模型均接受 PCM16；統一格式簡化 adapter 實作。

**格式對應**：
| Provider | 需要格式 | 轉換由 |
|----------|---------|-------|
| OpenAI Realtime | PCM16 24kHz | adapter upsample |
| Gemini Live | PCM16 16kHz | 無需轉換 |
| Ultravox | PCM16 16kHz | 無需轉換 |
| Moshi | PCM16 24kHz | adapter upsample |

---

### 4. Provider Adapter 介面設計

```python
class VoiceProvider(ABC):
    async def connect(self, session_config: SessionConfig) -> None: ...
    async def send_audio(self, chunk: bytes) -> None: ...
    async def interrupt(self) -> None: ...
    async def disconnect(self) -> None: ...
    # callbacks
    on_audio_chunk: Callable[[bytes], Awaitable[None]]
    on_turn_end: Callable[[], Awaitable[None]]
    on_interrupted: Callable[[], Awaitable[None]]
    on_error: Callable[[Exception], Awaitable[None]]
```

各 provider（`OpenAIRealtimeProvider`、`GeminiLiveProvider` 等）繼承此 ABC。

**MVP 實作的 Provider：**
- **Cloud**：OpenAI Realtime API（文件最完整、Semantic VAD、中英文支援）
- **本地**：GLM-4-Voice-9B int4 via 自建 voice bridge（Docker 部署，獨立 `GLM4VoiceProvider`，原生中文支援）

選擇原因：
- Moshi 僅支援英文，排除
- Qwen2.5-Omni 在單張 ~24 GiB GPU 上無法穩定運行（見 `local-model-findings.md`）：vLLM-Omni 三階段 pipeline 記憶體峰值超出單卡限制
- GLM-4-Voice-9B int4 僅需 ~12 GB VRAM，單張 RTX 4090（24 GB）可輕鬆運行
- GLM-4-Voice 架構較單純：語音 tokenizer（Whisper-based VQ encoder）+ LLM + flow-based audio decoder，無 vLLM-Omni 的多 process 拆分問題
- 使用情境中文為主夾雜英文，GLM 系列（智譜 AI）中文能力強
- Docker 部署確保環境一致性，不依賴本機 Python 環境

**Ultravox 預留擴充空間：**
Ultravox 自架需自建 WebSocket server（無現成 OpenAI 相容端點），與 LLaMA-Omni2 同屬模式 C。Provider Adapter 介面設計時預留 `UltravoxProvider` 位置，MVP 不實作但架構不封閉。未來加入步驟：
1. HF Transformers 載入 Ultravox 權重（或接 Ultravox Cloud API）
2. 實作 FastAPI WebSocket server（含 `PlaybackClearBuffer` / interrupt 協議）
3. 繼承 `VoiceProvider` ABC 實作 `UltravoxProvider`

**已知捨棄的 provider 特有功能**：
- OpenAI Semantic VAD → 降級為標準靜音 VAD
- OpenAI Image input、MCP tools → 此版本不支援
- Gemini session resumption（24h）→ 不實作

---

### 5. 為何選擇 WebSocket 而非 WebRTC

OpenAI Realtime API 同時支援 WebRTC 與 WebSocket。**選擇 WebSocket 的原因：**

- **API key 安全**：WebRTC 需前端直連 OpenAI，API key 會暴露在瀏覽器；WebSocket 讓 key 只存在後端
- **Provider Adapter 統一性**：Gemini Live、Ultravox、Moshi 皆使用 WebSocket，統一走後端代理才能讓所有 provider 共用同一介面
- **後端 VAD**：音訊需流經後端才能執行 Silero VAD；WebRTC 前端直連會繞過後端
- **Python 實作成本**：Python WebRTC（aiortc）需處理 STUN/TURN NAT 穿透，複雜度高；WebSocket 標準且易用

**代價**：WebSocket 模式下 OpenAI 不自動處理 truncation，需手動實作（見下方）。

---

### 6. Barge-in / Interrupt 實作（各 Provider）

#### OpenAI Realtime（WebSocket）

1. Server VAD 偵測語音 → 送 `input_audio_buffer.speech_started`，自動取消當前生成
2. 後端收到事件 → 送 `{"type": "interrupt"}` 至前端
3. 前端停止播放，計算已播放毫秒數，回傳 `{"type": "audio_end_ms", "ms": <已播放ms>}`
4. 後端送 `conversation.item.truncate`（含 `item_id`、`audio_end_ms`）給 OpenAI
5. OpenAI 從 context 移除未播出音訊與 transcript，確保後續對話 context 正確

**`audio_end_ms` 的作用：**

這個欄位乍看反直覺——既然 OpenAI 自己的 server VAD 偵測到使用者打斷，為什麼還需要我們回傳中斷點？

原因在於 OpenAI 知道「它送出了多少音訊」，但不知道「使用者實際聽到多少」。兩者因為網路延遲與前端 audio buffer 的存在而不同：OpenAI 在時間 T 已送出對應 8 秒的 chunks，但前端播放器可能只播到第 5 秒，後面 3 秒還在 queue 裡等待播放。

`conversation.item.truncate` 的 `audio_end_ms` 就是讓前端告訴 OpenAI「你送出的回應，使用者實際上只聽到前 X ms，請將 X ms 之後的內容從對話 context 中移除」。若不送這個值，OpenAI 會以為使用者聽完了完整回應，後續對話可能引用使用者根本沒聽到的內容，導致 context 錯亂。

此機制是 WebSocket 模式特有的補償措施；WebRTC 模式下前端直連 OpenAI，播放位置由 OpenAI 直接掌握，無需此步驟。

> 注意：`audio_end_ms` 只在 barge-in 觸發時才需要送出，正常 turn 結束時不需要。

**各 Provider 是否需要此機制：**

| Provider | 需要 `audio_end_ms`？ | 原因 |
|---|---|---|
| OpenAI Realtime（WebSocket） | ✅ 需要 | OpenAI 不知道前端實際播放位置，需手動 `conversation.item.truncate` |
| Qwen2.5-Omni via vLLM-Omni | ❌ 不需要 | Turn-based 架構：回應為完整音訊，不存在「播放中被打斷」場景 |
| Gemini Live | ❌ 不需要 | 收到 `interrupted: true` 時 Gemini 自動管理 context，無需手動 truncate |
| Ultravox | ❌ 不需要 | 有自己的中斷協議（`PlaybackClearBuffer`），context 由 Ultravox 自行處理 |
| Moshi | ❌ 不需要 | 全雙工架構，雙路音訊同時流動，沒有「回應被截斷」的概念 |

`Provider.end_of_speech()` 方法的設計同理：僅 OpenAI 系 provider 需要覆寫並送出 `input_audio_buffer.commit` + `response.create`，其他 provider 沿用 base class 的空實作即可。

#### Gemini Live

1. Server VAD 偵測語音 → response 帶 `interrupted: true`
2. 後端收到後送 `{"type": "interrupt"}` 至前端
3. Gemini 自動管理 context，不需手動 truncation

#### Ultravox（本地）

1. 後端 Silero VAD 偵測語音
2. 後端送 `UserTextMessage { urgency: "immediate" }` 給 Ultravox → 立即中斷生成
3. Ultravox server 送 `PlaybackClearBuffer` → 後端轉發 `{"type": "interrupt"}` 至前端
4. 前端清空音訊佇列

#### Moshi（本地）

Moshi 為原生全雙工架構，同時處理雙路音訊流（使用者 + 模型），天然支援語音重疊與打斷，不需額外 interrupt API。後端持續送音訊即可，Moshi 自動調整輸出。

---

### 6. 前端視覺設計方向

**概念**：*「Audio Terminal」* — 工業級精密儀器美學，以音訊波形為主視覺焦點。

**風格選擇**：
- **色彩**：深黑底（`#0a0a0a`）+ 螢光青綠主色（`#00ff9d`）+ 深灰輔助
- **字體**：`Space Mono`（等寬，強調精密感）搭配 `Syne`（標題，幾何感）
- **主視覺**：中央實時音訊波形（Web Audio API AnalyserNode），錄音時顯示輸入波形，播放時顯示輸出波形
- **互動設計**：單一大型圓形觸發按鈕（點擊開啟麥克風 / 再次點擊關閉），麥克風持續開啟期間可自由說話、等待回應、或中斷回應，狀態以色彩與動畫區分（靜止 / 聆聽 / 思考 / 說話）
- **模型選擇器**：底部抽屜式面板，以 pill badge 顯示各模型類型

**記憶點**：整個介面只有一個主互動元素，波形就是對話本身的視覺化。

---

### 7. WebSocket 協議（前後端）

**API key 管理原則：** API key 完全由後端 `.env` 管理，前端不傳送也不儲存任何 key。

前端 → 後端：
```json
{ "type": "start_session", "model": "auto" }
{ "type": "audio_chunk", "data": "<base64 PCM16>" }
{ "type": "audio_end_ms", "ms": 1234 }
{ "type": "barge_in" }
{ "type": "switch_model", "model": "openai" }
{ "type": "end_stream" }
```

後端 → 前端：
```json
{ "type": "session_started", "session_id": "...", "model": "openai" }
{ "type": "model_info", "model": "openai", "reason": "local unavailable, fallback to cloud" }
{ "type": "audio_chunk", "data": "<base64 PCM16>" }
{ "type": "interrupt" }
{ "type": "turn_end" }
{ "type": "error", "message": "..." }
```

**Open-mic 互動模型：**

麥克風在整個對話期間持續開啟，音訊持續串流至後端。State 完全由後端事件驅動：
- 麥克風開啟 → `listening`
- 收到 `audio_chunk` → `speaking`
- 收到 `interrupt` → 前端停止播放，回傳 `audio_end_ms`，切回 `listening`
- 收到 `turn_end` → 切回 `listening`（麥克風不關閉）
- 使用者按下 STOP → 麥克風關閉，切回 `idle`

Server VAD（OpenAI / Gemini）負責偵測使用者說話結束並自動觸發回應，前端不需手動送 commit。

---

### 8. 開源模型部署架構

#### Moshi（自包推理引擎）

Moshi 由 Kyutai 從頭實作，**不依賴 vLLM / HuggingFace Transformers**，內建完整的推理 stack：

- **Mimi**：自研神經音訊 codec，負責音訊 ↔ tokens 轉換
- **LMModel / LMGen**：自研 transformer 推理，非 HF `generate()`
- **`streaming_forever()`**：持續串流推理，每 80ms 吃一幀音訊、吐一幀音訊，模型不停止
- **WebSocket server**：內建，`python -m moshi_mlx.server` 即啟動

MLX 版本將 PyTorch ops 換成 Apple MLX ops，利用 Apple Silicon unified memory + Metal 加速，架構相同。

```bash
# M3 Max（MLX）
pip install moshi_mlx
python -m moshi_mlx.server --hf-repo kyutai/moshiko-mlx-q8
# → localhost:8998

# RTX 4090（PyTorch）
pip install moshi
python -m moshi.server --hf-repo kyutai/moshiko-pytorch-bf16
# → localhost:8998
```

#### GLM-4-Voice（自建 voice bridge）

智譜 AI 的 GLM-4-Voice 是端到端語音對話模型，pipeline 分三個組件：

| 組件 | 模型 | 說明 |
|------|------|------|
| 語音 tokenizer | `THUDM/glm-4-voice-tokenizer`（Whisper-large-v3 + VQ layer） | 將音訊量化為離散 token，12.5 tokens/sec |
| LLM | `THUDM/glm-4-voice-9b`（9B params，BitsAndBytes NF4 int4，~12 GB VRAM） | 接受交錯文字/音訊 token，輸出交錯回應 |
| 音訊 decoder | `THUDM/glm-4-voice-decoder`（flow-matching + HiFT vocoder） | 將音訊 token 解碼為 22050 Hz 波形 |

```
音訊輸入（16kHz WAV）
  → WhisperVQEncoder → <|audio_N|> tokens（12.5/sec）
  → GLM-4-Voice LLM generate（int4）→ 交錯 text + audio token stream
  → AudioDecoder（分段，block_size [25,50,100,150,200] tokens）→ 22050 Hz WAV chunks
  → 後端重採樣至 24kHz PCM16 → 前端播放
```

**為何不能用 vLLM-Omni / OpenAI-compatible API：**
GLM-4-Voice 無公開的 OpenAI-compatible 伺服器。官方僅提供 Gradio demo（`web_demo.py`）與底層 `model_server.py`（只處理 LLM，不含 tokenizer / decoder）。需自建 bridge 整合三個組件。

**部署方式：自建 `glm_voice/` Docker service（profiles: local-model）**

```
glm_voice/
  Dockerfile       ← pytorch/pytorch:2.3.0-cuda12.1-cudnn8-devel base
                      git clone GLM-4-Voice repo + pip install deps + bitsandbytes
  voice_bridge.py  ← FastAPI server，整合完整 pipeline
```

**voice_bridge.py API（SSE streaming）：**

```
POST /v1/voice/chat
  Request:  { audio_b64: str, history: list[{role, content}],
               temperature: float=0.2, max_new_tokens: int=2000 }
  Response: SSE stream（Content-Type: text/event-stream）
    data: {"type": "audio_chunk", "audio_b64": "<22050 Hz WAV block>"}
    ...（每解碼一個 block 就 yield 一次）
    data: {"type": "done", "text": "<完整文字回應>"}

GET /health → {"status": "ok"}
```

SSE 讓 first-audio latency 約 2-5 秒（前 25 音訊 token 解碼完即送出），而非等全部生成（可能 20-30 秒）。

**`GLM4VoiceProvider` 實作流程（VAD 在 Provider 內，與 voice_bridge 解耦）：**

1. `send_audio()` 累積 PCM16 chunks；內建 Silero VAD（`handles_own_vad = True`）
2. VAD 偵測靜音 → `_trigger_request()`：打包 buffer 為 WAV（base64），POST `{base_url}/v1/voice/chat`（`stream=True`）
3. 逐行消費 SSE：
   - `audio_chunk` → 解碼 WAV（22050 Hz）→ 重採樣至 24kHz PCM16 → `on_audio_chunk()`
   - `done` → `on_turn_end()`

**音訊格式轉換一覽：**

| 階段 | 格式 |
|------|------|
| 前端 → 後端 | PCM16 16kHz（WebSocket） |
| 後端 → voice_bridge | WAV 16kHz（base64，HTTP POST body） |
| voice_bridge → 後端 | WAV 22050 Hz（base64，SSE chunks） |
| 後端 → 前端 | PCM16 24kHz（WebSocket，librosa 重採樣） |

#### LLaMA-Omni2（HF Transformers + 自包 server）

架構較複雜，依賴多個元件：
- **Whisper-large-v3**：語音編碼器
- **CosyVoice 2**：flow-matching vocoder 生成語音
- 無內建 WebSocket server，需自行用 FastAPI 包裝

部署步驟：
```bash
git clone https://github.com/ictnlp/LLaMA-Omni2
conda create -n llama-omni2 python=3.10
pip install -r requirements.txt
# 下載 Whisper + CosyVoice 2 weights
python server.py  # 自行實作
```

> LLaMA-Omni2 部署複雜度最高，不建議作為 MVP 首選本地模型。

---

## Risks / Trade-offs

- **PCM16 上採樣品質** → OpenAI / Moshi 需要 24kHz，Python 端使用 `librosa.resample`；品質可接受但有微小延遲。
- **Silero VAD 誤判** → Silero VAD 準確度在有背景噪音時下降；可提供靈敏度調整設定作為緩解。使用喇叭時，前端 `echoCancellation: true`（WebRTC AEC）無法完全阻止回音送往後端——`AudioRecorder.onChunk` 無條件每 100ms 送出音訊，不感知 AudioQueue 播放狀態；AEC 是信號處理層，對突發 noise burst 反應不及。耳機使用者無此問題（物理隔絕）。
- **模型切換中斷體驗** → 切換模型需要重建 session，約 1-2 秒空白；前端需顯示明確的切換中狀態。
- **Provider API 費用** → Cloud API 按使用量計費，原型階段應設計使用量上限保護。
- **本地模型量化與低資源部署** → 各模型量化支援程度不一，影響可部署的硬體範圍：

  | 模型 | 量化格式 | 最低 VRAM | CPU 可行？ |
  |------|---------|----------|-----------|
  | Moshi MLX | q4 / q8（MLX） | Apple Silicon only | ❌ 僅 Apple Silicon |
  | Moshi PyTorch | ❌ 不支援量化 | 24GB | ❌ |
  | GLM-4-Voice-9B | BitsAndBytes NF4 int4 | ~12GB | ⚠️ 延遲過高 |
  | LLaMA-Omni2-0.5B | HF FP16 | ~2GB | ⚠️ 延遲過高 |

  **CPU only 機器無法滿足即時語音延遲要求（< 1.5s）**，Auto Router 應在此情況強制 fallback 至 Cloud API。
  
  分層策略：
  - Tier 0（CPU only）→ 強制 Cloud API
  - Tier 1（< 12GB VRAM）→ 強制 Cloud API（GLM-4-Voice int4 最低需求）
  - Tier 2（12–24GB VRAM）→ GLM-4-Voice-9B int4
  - Tier 3（Apple Silicon）→ Moshi MLX q8
  - Tier 4（24GB+ VRAM）→ Moshi PyTorch / 全精度

---

## Open Questions

- **複雜度感知路由（v2）**：Auto 模式目前依健康狀態路由；未來可在 turn 結束後分析語音文字（長度、關鍵字、語意），若判斷複雜度高則於下一輪升級至 Cloud API。需解決：context 轉移、分類器選型、誤判率容忍度。
- **硬體感知自動模型選擇（v2）**：Auto Router 目前假設模型服務由部署者手動啟動（含正確量化版本）。未來應實作三個元件：
  1. **資源偵測**：啟動時透過 `torch.cuda.get_device_properties()` 偵測 GPU VRAM 大小（車用裝置、邊緣裝置等異質硬體場景）
  2. **模型目錄（model_catalog.yaml）**：紀錄本地已下載的模型、最低 VRAM 需求、量化格式、平台限制（如 Apple Silicon only）
  3. **動態模型啟動**：根據偵測到的 VRAM 從目錄挑選最佳量化版本，自動啟動對應的推理 server

  此功能讓同一份程式碼在 M3 Max、RTX 4090、低資源車用 GPU 上均能自動選到可執行的模型，不需人工介入。MVP 階段部署者手動配置，此需求列為 v2。


- **GLM-4-Voice first-audio latency 實測**：SSE 分段解碼（block_size 25→200 tokens）理論上 first audio ~2-5s，但受 int4 量化速度、GPU 排程影響，實際延遲待測量。
- **Moshi 最新版本相容性**：Moshi 商業化後（Gradium）API 是否有變更，需確認開源版本仍可用。
- **前端框架版本**：是否使用 React 19 的 concurrent features？原型階段建議維持 React 18 穩定版。
