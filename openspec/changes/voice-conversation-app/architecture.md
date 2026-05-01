# Voice Agent Architecture

## 系統總覽

```
┌─────────────────────────────────────────────────────────────────────┐
│                        瀏覽器前端 (React + Vite)                      │
│                                                                     │
│  ┌─────────────┐   ┌──────────────┐   ┌───────────────────────┐   │
│  │ AudioRecorder│   │ AudioPlayback│   │   WaveformVisualizer  │   │
│  │             │   │              │   │  (Web Audio AnalyserNode)│  │
│  │ MediaRecorder│   │ AudioQueue   │   │                       │   │
│  │ echoCancellation│  │ BufferSource│   │  ~~~~  →  ~~~~        │   │
│  └──────┬──────┘   └──────▲───────┘   └───────────────────────┘   │
│         │ PCM16 chunks     │ PCM16 chunks                           │
│         │                  │ + interrupt                            │
│  ┌──────▼──────────────────┴───────────────────────────────────┐   │
│  │               useVoiceSocket (WebSocket hook)                │   │
│  └──────────────────────────┬───────────────────────────────────┘  │
│                              │                                      │
│  ┌───────────────────────────▼────────────────────────────────┐    │
│  │                    ModelSelector                            │    │
│  │   [ Auto ▼ ]  [ OpenAI ]  [ Gemini ]  [ Moshi ]  [ Qwen ] │    │
│  └─────────────────────────────────────────────────────────────┘   │
└──────────────────────────────┬──────────────────────────────────────┘
                               │ WebSocket (自訂協議)
                               │ audio_chunk / barge_in
                               │ switch_model / end_stream
                               │ ← interrupt / audio_chunk / turn_end
                               │
┌──────────────────────────────▼──────────────────────────────────────┐
│                       後端 (FastAPI + uvicorn)                       │
│                                                                      │
│  ┌─────────────────────────────────────────────────────────────┐    │
│  │                  WebSocket Handler (/ws/voice)               │    │
│  └────────────────────────┬────────────────────────────────────┘    │
│                           │                                          │
│  ┌────────────────────────▼────────────────────────────────────┐    │
│  │                    SessionManager                            │    │
│  │    session_id │ 對話歷史 │ context 截斷 │ 逾時 30s           │    │
│  └────────────────────────┬────────────────────────────────────┘    │
│                           │                                          │
│  ┌────────────────────────▼────────────────────────────────────┐    │
│  │                   AutoModelRouter                            │    │
│  │                                                              │    │
│  │   使用者選 Auto？                                             │    │
│  │   ├─ health check 本地 (2s timeout)                         │    │
│  │   │   ├─ 通過 → 本地模型                                     │    │
│  │   │   └─ 失敗 → Cloud API (若有 key)                        │    │
│  │   └─ 指定模型 → 直接路由                                      │    │
│  └────────────────────────┬────────────────────────────────────┘    │
│                           │                                          │
│  ┌────────────────────────▼────────────────────────────────────┐    │
│  │              VoiceProvider (ABC 統一介面)                     │    │
│  │   connect() / send_audio() / interrupt() / disconnect()      │    │
│  │   on_audio_chunk / on_turn_end / on_interrupted / on_error   │    │
│  └──┬──────────────┬──────────────┬────────────────────────────┘    │
│     │              │              │                                   │
│  ┌──▼───┐    ┌─────▼────┐   ┌────▼──────────────────────────────┐  │
│  │OpenAI│    │  Gemini  │   │        本地模型 Providers          │  │
│  │Realtime    │Live     │   │                                    │  │
│  │Provider│  │Provider  │   │  ┌───────────┐  ┌──────────────┐  │  │
│  │        │  │          │   │  │  Moshi    │  │  QwenOmni    │  │  │
│  │  VAD:  │  │  VAD:    │   │  │ Provider  │  │  Provider    │  │  │
│  │ server │  │ server   │   │  │           │  │              │  │  │
│  │        │  │          │   │  │ VAD:      │  │ VAD:         │  │  │
│  │Interrupt: │Interrupt:│   │  │ Silero ←──┼──┼─ Silero      │  │  │
│  │item.  │  │interrupt:│   │  │ (後端)    │  │ (後端)       │  │  │
│  │truncate│  │true      │   │  └───────────┘  └──────────────┘  │  │
│  └──┬────┘  └─────┬────┘   └──────┬────────────────┬────────────┘  │
│     │             │                │                │                │
│     │     ┌───────▼──────┐  ┌──────▼──────┐        │                │
│     │     │  Silero VAD  │  │  Silero VAD │        │                │
│     │     │  (本地僅用)  │  │  (本地僅用) │        │                │
│     │     └──────────────┘  └─────────────┘        │                │
└─────┼──────────────────────────────────────-────────┼────────────────┘
      │                                               │
      │ WebSocket                                     │ HTTP REST
      ▼                                               ▼
┌───────────────┐                        ┌────────────────────────────┐
│  Cloud APIs   │                        │      本地模型服務           │
│               │                        │                            │
│ ┌───────────┐ │                        │ ┌──────────────────────┐  │
│ │  OpenAI   │ │                        │ │  Moshi MLX server    │  │
│ │ Realtime  │ │                        │ │  localhost:8998       │  │
│ │    API    │ │                        │ │  (pip install moshi_mlx)│ │
│ └───────────┘ │                        │ └──────────────────────┘  │
│               │                        │                            │
│ ┌───────────┐ │                        │ ┌──────────────────────┐  │
│ │  Gemini   │ │                        │ │  vLLM-Omni           │  │
│ │  3.1 Flash│ │                        │ │  localhost:8000       │  │
│ │  Live API │ │                        │ │  POST /v1/chat/       │  │
│ └───────────┘ │                        │ │  completions         │  │
└───────────────┘                        │ │  (音訊 I/O base64)    │  │
                                         │ └──────────────────────┘  │
                                         └────────────────────────────┘
```

## Audio 資料流

```
[麥克風] → PCM16/16kHz chunks (100ms)
    │
    ├─ WebSocket → [後端]
    │                 │
    │          [音訊格式轉換]  PCM16 16kHz → 24kHz (OpenAI/Moshi 需要)
    │                 │
    │          [Provider Adapter] → [模型]
    │
    └─ (本地模型時) [後端 Silero VAD] 同時分析 chunks
                          │
                          └─ 偵測語音結束 → 打包音訊 → 送 QwenOmniProvider

[Cloud 模型] → PCM16 audio chunks（串流）
    │
    └─ WebSocket → [前端 AudioQueue] → 無縫播放

[QwenOmni 本地] → turn-based 流程
    │  Silero VAD 偵測靜音
    │  → 累積 PCM chunks 打包成 WAV (base64)
    │  → POST /v1/chat/completions {modalities: ["audio"]}
    │  → 等待完整回應 → message.audio.data (base64)
    └─ → 解碼 PCM → WebSocket → [前端 AudioQueue] → 播放
```

## Interrupt / Barge-in 流程

```
模型說話中...
    │
    ├─ [Cloud] OpenAI server VAD 偵測語音
    │       → speech_started event
    │       → 後端送 {type: "interrupt", audio_end_ms: N}
    │       → 前端停止播放，回傳 audio_end_ms
    │       → 後端送 conversation.item.truncate 給 OpenAI ← 必要！
    │
    ├─ [Cloud] Gemini server VAD 偵測語音
    │       → interrupted: true
    │       → 後端送 {type: "interrupt"}
    │       → 前端停止播放（Gemini 自動處理 context）
    │
    └─ [本地 QwenOmni] turn-based，無需 barge-in 機制
            回應為完整 base64 音訊，播放前已等待模型跑完
            不存在「模型說話中被打斷」的場景
            Silero VAD 用於偵測使用者說話結束（觸發送出請求）
```

## VAD 策略

```
┌─────────────────┬──────────────────────┬──────────────────────────────────────┐
│ Provider        │ VAD 位置             │ 機制                                  │
├─────────────────┼──────────────────────┼──────────────────────────────────────┤
│ OpenAI Realtime │ Server-side          │ Semantic VAD（最佳）                   │
│ Gemini Live     │ Server-side          │ 可調靈敏度                             │
│ Qwen2.5-Omni    │ 後端 Silero VAD      │ 偵測靜音後整段送出（turn-based）        │
└─────────────────┴──────────────────────┴──────────────────────────────────────┘
```
