## Why

目前主流語音 AI 方案都採用 STT → LLM → TTS 的三段式管線，每個環節都會造成延遲累積與資訊損失（語調、情緒、語速等聲學特徵在轉文字時消失）。本專案透過多模態模型直接處理音訊，提供更自然、低延遲的語音對話體驗。

## What Changes

- 建立前端語音錄製介面，可即時串流音訊至後端
- 建立後端語音對話服務，直接接受音訊輸入並回傳音訊回應
- 整合支援原生音訊輸入/輸出的多模態模型（如 Gemini 2.0 Flash、GPT-4o Audio、Ultravox、Moshi）
- 支援可替換的模型後端（API 或本地開源模型）
- 前端提供模型選擇器，使用者可在對話前或對話中切換使用的模型，並支援 Auto 模式自動路由
- 支援使用者打斷（barge-in）：模型回應途中使用者可直接開口，系統即時中斷音訊播放並處理新輸入
- **BREAKING**: 不使用獨立的 STT/TTS 模組，語音處理由多模態模型統一負責

## Capabilities

### New Capabilities

- `audio-capture`: 前端瀏覽器音訊錄製與串流，支援 WebSocket 即時傳輸
- `voice-conversation-session`: 對話 session 管理，維護多輪對話歷史與上下文
- `multimodal-model-backend`: 後端多模態模型整合層，支援多種模型 API 與本地模型切換
- `audio-response-playback`: 後端回傳音訊串流，前端即時播放
- `barge-in-detection`: 偵測使用者在模型回應期間開口說話，立即中斷當前音訊輸出並切換為聆聽狀態
- `model-selector`: 前端模型選擇介面，列出可用模型供使用者切換；切換時通知後端更新當前 session 使用的模型
- `auto-model-router`: 後端路由機制，當使用者選擇 Auto 模式時，依據本地模型服務健康狀態、網路連線、API key 是否設定，自動決定使用本地模型或 Cloud API

### Modified Capabilities

（無現有規格）

## Impact

- **前端**: 需要瀏覽器 MediaRecorder API / WebAudio API；建議使用 React 或原生 Web Components
- **後端**: 需要 WebSocket server（FastAPI / Node.js）；模型整合需考量 audio chunk 格式（PCM、Opus、MP3）
- **支援模型**:

  **Cloud API：**

  | 模型 | 協定 | 特色 |
  |------|------|------|
  | **OpenAI Realtime API** | WebRTC / WebSocket | 原生音訊 I/O，Semantic VAD，支援 image input |
  | **Gemini 3.1 Flash Live** | WebSocket | 全雙工，可調 VAD 靈敏度，session resumption 24h |
  | **Qwen3.5 Omni** | WebSocket | 原生輪流意圖辨識，256k context |

  **開源本地部署：**

  | 模型 | 參數 | M3 Max | RTX 4090 | 部署方式 | 特色 |
  |------|------|--------|----------|---------|------|
  | **Moshi** (Kyutai) | 7B | ✅ MLX 版 | ✅ PyTorch | 自包推理引擎，`pip install` 即啟動 | 全雙工，200ms 延遲，無需推理框架 |
  | **Qwen2.5-Omni** | 3B / 7B | ⚠️ AWQ 量化 | ✅ | vLLM-Omni，`/v1/realtime` OpenAI 相容 | OpenAI adapter 可直接複用，改 base URL 即可 |
  | **LLaMA-Omni2** | 0.5B–14B | ⚠️ 小版本 | ✅ 7B | HF Transformers + 自包 FastAPI server | 需 Whisper + CosyVoice 2，部署複雜，不建議 MVP |

  > **MVP 實作：** Cloud → OpenAI Realtime API；本地 → Qwen2.5-Omni-3B AWQ（vLLM-Omni，Docker 部署）。使用情境為中文夾雜英文，Qwen2.5-Omni 原生中文支援最佳，且 vLLM-Omni 提供 OpenAI 相容端點可直接複用 adapter。Provider Adapter 介面保留 Ultravox 擴充空間，其餘 provider 後續加入。
- **延遲目標**: 端到端回應 < 1.5 秒（串流模式下首個音訊 chunk < 500ms）
- **打斷延遲**: 偵測到使用者開口後 < 200ms 停止播放
- **VAD 策略**:
  - OpenAI Realtime、Gemini Live → 使用各自 server-side VAD（品質較高，Gemini 支援靈敏度調整）
  - Ultravox、Moshi 等本地模型 → 視 VAD 支援情況，必要時補上 client-side VAD（Silero VAD / WebAssembly）
