## Context

本專案建立一個多模態語音對話 app，前端錄製並串流音訊，後端透過 Provider Adapter 層將音訊交給多模態模型處理，再將模型生成的音訊串流回前端播放。核心差異點在於不使用 STT/TTS 管線，而是讓模型直接處理音訊 I/O。

參考：proposal.md（動機與需求）、specs/**（各 capability 規格）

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
- **本地**：Qwen2.5-Omni-3B AWQ via vLLM-Omni（Docker 部署，OpenAI adapter 直接複用，原生中文支援）

選擇原因：
- Moshi 僅支援英文，排除
- Qwen2.5-Omni 透過 vLLM-Omni 提供 OpenAI 相容 `/v1/realtime` 端點，`OpenAIRealtimeProvider` 只需改 base URL
- 使用情境中文為主夾雜英文，Qwen 系列中文能力最強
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
3. 前端停止播放，回傳已播放的 `audio_end_ms`
4. 後端送 `conversation.item.truncate`（含 `item_id`、`audio_end_ms`）給 OpenAI
5. OpenAI 從 context 移除未播出音訊與 transcript，確保後續對話 context 正確

> 若不送 truncation，模型以為使用者已聽完完整回應，後續 context 會錯亂。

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
- **互動設計**：單一大型圓形觸發按鈕（按住說話 / 點擊切換），狀態以色彩與動畫區分（靜止 / 聆聽 / 思考 / 說話）
- **模型選擇器**：底部抽屜式面板，以 pill badge 顯示各模型類型

**記憶點**：整個介面只有一個主互動元素，波形就是對話本身的視覺化。

---

### 7. WebSocket 協議（前後端）

前端 → 後端：
```json
{ "type": "audio_chunk", "data": "<base64 PCM16>" }
{ "type": "barge_in" }
{ "type": "switch_model", "model": "gemini-live" }
{ "type": "end_stream" }
```

後端 → 前端：
```json
{ "type": "audio_chunk", "data": "<base64 PCM16>" }
{ "type": "interrupt" }
{ "type": "turn_end" }
{ "type": "error", "message": "..." }
```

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

#### Qwen2.5-Omni / Qwen3-Omni（vLLM-Omni）

Alibaba 維護了一個 vLLM fork（**vLLM-Omni**），專門支援 Omni 系列模型，並提供 **OpenAI Realtime API 相容的 `/v1/realtime` WebSocket endpoint**：

```bash
pip install vllm>=0.8.5  # 或 vllm-omni
vllm serve Qwen/Qwen2.5-Omni-7B --dtype auto
# → localhost:8000/v1/realtime（OpenAI Realtime 相容）
```

**關鍵優勢**：endpoint 格式與 OpenAI Realtime API 相同，`OpenAIRealtimeProvider` adapter 可直接複用，只需改 base URL。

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
- **Silero VAD 誤判** → Silero VAD 準確度在有背景噪音時下降；可提供靈敏度調整設定作為緩解。
- **模型切換中斷體驗** → 切換模型需要重建 session，約 1-2 秒空白；前端需顯示明確的切換中狀態。
- **Provider API 費用** → Cloud API 按使用量計費，原型階段應設計使用量上限保護。
- **本地模型量化與低資源部署** → 各模型量化支援程度不一，影響可部署的硬體範圍：

  | 模型 | 量化格式 | 最低 VRAM | CPU 可行？ |
  |------|---------|----------|-----------|
  | Moshi MLX | q4 / q8（MLX） | Apple Silicon only | ❌ 僅 Apple Silicon |
  | Moshi PyTorch | ❌ 不支援量化 | 24GB | ❌ |
  | Qwen2.5-Omni-3B | AWQ INT4 | ~3GB | ⚠️ 延遲過高 |
  | Qwen2.5-Omni-7B | AWQ INT4 | ~5GB | ⚠️ 延遲過高 |
  | LLaMA-Omni2-0.5B | HF FP16 | ~2GB | ⚠️ 延遲過高 |

  **CPU only 機器無法滿足即時語音延遲要求（< 1.5s）**，Auto Router 應在此情況強制 fallback 至 Cloud API。
  
  分層策略：
  - Tier 0（CPU only）→ 強制 Cloud API
  - Tier 1（4–8GB VRAM）→ Qwen2.5-Omni-3B AWQ
  - Tier 2（8–16GB VRAM）→ Qwen2.5-Omni-7B AWQ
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


- **Qwen3.5 Omni WebSocket 協議**：官方文件尚未確認本地部署的 WebSocket API 格式，adapter 實作可能需要額外研究。
- **Moshi 最新版本相容性**：Moshi 商業化後（Gradium）API 是否有變更，需確認開源版本仍可用。
- **前端框架版本**：是否使用 React 19 的 concurrent features？原型階段建議維持 React 18 穩定版。
