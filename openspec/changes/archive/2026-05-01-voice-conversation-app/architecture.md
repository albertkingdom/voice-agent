# Voice Agent Architecture

## 版本紀錄

| 版本 | 日期 | 更新說明 |
|------|------|---------|
| 0.3.0 | 2026-05-01 | 將 Gemini Live 標註為 planned；目前實作只有 OpenAI Realtime + GLM-4-Voice |
| 0.2.0 | 2026-05-01 | 移除已放棄的 Qwen2.5-Omni / Moshi，改為 GLM-4-Voice + voice_bridge SSE |
| 0.1.0 | 2026-04-25 | 初版：OpenSpec 設計階段，規劃支援 OpenAI / Gemini / Moshi / Qwen-Omni |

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
│  │   [ Auto ▼ ]  [ OpenAI ]  [ GLM-4-Voice ]  [ Gemini* ]     │    │
│                                              * = planned     │    │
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
│  ┌──▼───┐    ┌─────────────┐  ┌────▼──────────────────────────────┐  │
│  │OpenAI│    │  Gemini     │  │        本地模型 Provider           │  │
│  │Realtime    │Live*        │  │                                    │  │
│  │Provider│  │ (planned)   │  │  ┌──────────────────────────────┐ │  │
│  │        │  │             │  │  │  GLM4Voice Provider          │ │  │
│  │  VAD:  │  │  VAD:       │  │  │                              │ │  │
│  │ server │  │ server      │  │  │  VAD: Silero（後端）          │ │  │
│  │        │  │             │  │  │  Bridge: voice_bridge SSE    │ │  │
│  │Interrupt: │Interrupt:   │  │  │  Reference audio: 固定音色    │ │  │
│  │item.  │  │interrupt:    │  │  │                              │ │  │
│  │truncate│  │true         │  │  └──────────────────────────────┘ │  │
│  └──┬────┘  └─────────────┘  └──────────────┬─────────────────────┘  │
│     │                                       │                          │
│     │     ┌──────────────┐                  │                          │
│     │     │  Silero VAD  │                  │                          │
│     │     │  (本地僅用)  │                  │                          │
│     │     └──────────────┘                  │                          │
└─────┼──────────────────────────────────────-┼──────────────────────────┘
      │                                               │
      │ WebSocket                                     │ HTTP SSE
      ▼                                               ▼
┌───────────────┐                        ┌────────────────────────────┐
│  Cloud APIs   │                        │      本地模型服務           │
│               │                        │                            │
│ ┌───────────┐ │                        │ ┌──────────────────────┐  │
│ │  OpenAI   │ │                        │ │  voice_bridge        │  │
│ │ Realtime  │ │                        │ │  (FastAPI + GLM-4-   │  │
│ │    API    │ │                        │ │   Voice + Decoder)   │  │
│ └───────────┘ │                        │ │  glm-4-voice:8000    │  │
│               │                        │ │  POST /v1/voice/chat │  │
│ ┌───────────┐ │                        │ │  (SSE 串流音訊回應)   │  │
│ │  Gemini*  │ │                        │ └──────────────────────┘  │
│ │  Live API │ │                        └────────────────────────────┘
│ │ (planned) │ │
│ └───────────┘ │
└───────────────┘

* = 規劃中，尚未實作
```

> 註：本地模型方案最初目標為 Qwen2.5-Omni（vLLM-Omni 三階段 pipeline），但於單張 24 GiB GPU 上記憶體配置失敗。完整嘗試紀錄與根因分析見 `local-model-findings.md`。最終採用 GLM-4-Voice-9B（NF4 量化）配合 voice_bridge SSE server。

## Audio 資料流

```
[麥克風] → PCM16/16kHz chunks (100ms)
    │
    ├─ WebSocket → [後端]
    │                 │
    │          [音訊格式轉換]  PCM16 16kHz → 24kHz (OpenAI/GLM 需要)
    │                 │
    │          [Provider Adapter] → [模型]
    │
    └─ (本地模型時) [後端 Silero VAD] 同時分析 chunks
                          │
                          └─ 偵測語音結束 → 打包音訊 → 送 GLM4VoiceProvider

[Cloud 模型] → PCM16 audio chunks（串流）
    │
    └─ WebSocket → [前端 AudioQueue] → 無縫播放

[GLM-4-Voice 本地] → turn-based 流程
    │  Silero VAD 偵測靜音
    │  → 累積 PCM chunks 打包成 WAV (base64)
    │  → POST /v1/voice/chat（SSE 串流）
    │  → 逐 block 收 audio_chunk events（22050 Hz WAV → 24 kHz PCM16）
    │  → 收到 done event → text 寫入 history
    └─ → WebSocket → [前端 AudioQueue] → 串流播放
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
    ├─ [Cloud] Gemini* server VAD 偵測語音（* = 規劃中）
    │       → interrupted: true
    │       → 後端送 {type: "interrupt"}
    │       → 前端停止播放（Gemini 自動處理 context）
    │
    └─ [本地 GLM-4-Voice] turn-based，無 server-side barge-in
            SSE 串流邊生成邊播放，但模型講話期間不接收新 user 音訊
            （前端 echo guard：AudioQueue.isPlaying() 時 mic chunk 不送出）
            Silero VAD 用於偵測使用者說話結束（觸發送出請求）
```

## VAD 策略

```
┌─────────────────┬──────────────────────┬──────────────────────────────────────┐
│ Provider        │ VAD 位置             │ 機制                                  │
├─────────────────┼──────────────────────┼──────────────────────────────────────┤
│ OpenAI Realtime │ Server-side          │ Semantic VAD（最佳）                   │
│ Gemini Live*    │ Server-side          │ 可調靈敏度（* 規劃中，未實作）          │
│ GLM-4-Voice     │ 後端 Silero VAD      │ 偵測靜音後整段送出（turn-based）        │
└─────────────────┴──────────────────────┴──────────────────────────────────────┘
```
