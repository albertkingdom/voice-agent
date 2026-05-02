## ADDED Requirements

### Requirement: Provider Adapter 介面
系統 SHALL 定義統一的 VoiceProvider 介面，所有模型 adapter 必須實作此介面，前端與後端核心邏輯僅依賴此介面。

#### Scenario: 介面方法完整性
- **WHEN** 新增一個 provider adapter
- **THEN** 該 adapter 必須實作 connect()、sendAudioChunk()、interrupt()、disconnect()、onAudioChunk callback、onTurnEnd callback

#### Scenario: 介面替換
- **WHEN** 切換至不同 provider
- **THEN** 後端核心邏輯無需修改，僅替換 adapter 實例

### Requirement: 支援 Cloud API Provider
系統 SHALL 提供 OpenAI Realtime API、Gemini 3.1 Flash Live、Qwen3.5 Omni 的 adapter 實作。

#### Scenario: OpenAI Realtime 連線
- **WHEN** 選擇 OpenAI Realtime provider 且提供有效 API key
- **THEN** 系統透過 WebSocket 建立 session 並可收發音訊

#### Scenario: Gemini Live 連線
- **WHEN** 選擇 Gemini Live provider 且提供有效 API key
- **THEN** 系統透過 WebSocket 建立 session，並配置 server-side VAD 靈敏度

#### Scenario: API key 無效
- **WHEN** 提供的 API key 驗證失敗
- **THEN** 系統回傳明確錯誤訊息，不建立 session

### Requirement: 支援本地開源模型
系統 SHALL 提供至少一個本地開源語音模型 adapter，支援連接本地部署的模型服務。

> 實作備註（2026-05-01）：原規劃 Ultravox + Moshi，最終採用 GLM-4-Voice-9B (NF4 int4)。Ultravox 保留 stub，Moshi deferred。Qwen2.5-Omni 嘗試失敗，原因見 `local-model-findings.md`。

#### Scenario: 本地模型連線
- **WHEN** 選擇本地 provider 並提供有效的 endpoint URL
- **THEN** 系統連接本地模型服務並建立語音 session

#### Scenario: 本地模型無法連線
- **WHEN** 本地模型服務未啟動或 endpoint 無效
- **THEN** 系統回傳連線失敗錯誤，建議使用者確認服務狀態

### Requirement: 本地模型音質穩定性
若本地模型採用 streaming token-to-audio decoder（如 GLM-4-Voice 的 flow + HiFT pipeline），系統 SHALL 對冷啟動與偶發數值不穩定提供防護機制。

> 背景：原始 decoder 在首 block 容易爆音，且每次推論音色不一致。完整分析見 `known-issues.md` Issue #1 / #3。

#### Scenario: Decoder cold-start
- **WHEN** 本地模型服務啟動完成
- **THEN** 系統 SHALL 預先執行一次 dummy decode（warmup），讓 CUDA kernel 與內部 buffer 完成初始化

#### Scenario: 音色一致性
- **WHEN** 設定有效的 reference audio（環境變數 `GLM_VOICE_REF_AUDIO`）
- **THEN** 系統 SHALL 在每次 token2wav 傳入固定的 prompt_token / prompt_feat，使每次回答音色一致

#### Scenario: 爆音守衛
- **WHEN** 解碼出的 audio block `peak >= 0.99 AND rms > 0.15`（同時 clipping 且超過正常語音 RMS）
- **THEN** 系統 SHALL 丟棄該 block 但繼續產生後續 block，不取消整段回應

### Requirement: 對話歷史傳遞
系統 SHALL 確保 provider 在每一輪請求都能讀到當下完整的 session history，而非 session 啟動瞬間的 snapshot。

#### Scenario: 累積對話
- **WHEN** session 在 turn N 結束、turn N+1 開始
- **THEN** provider 在發送 turn N+1 請求時 SHALL 看到包含 turn N 的 history

#### Scenario: 模型切換
- **WHEN** 使用者於對話中切換 provider
- **THEN** 新 provider 的 connect() SHALL 收到累積至切換時刻的 session history（含舊 provider 的 assistant 回應）

#### Scenario: User 端 transcription
- **WHEN** Provider 提供 server-side transcription（如 OpenAI Realtime 啟用 `input_audio_transcription`）
- **THEN** session history 的 user role SHALL 記錄真實 transcript 而非 placeholder
- **AND** 不提供 transcription 的 provider（如 GLM-4-Voice）SHALL 使用 placeholder（如 `[語音]`）保持 turn 結構完整

### Requirement: Audio 格式處理
系統 SHALL 負責在統一的內部格式（PCM16, 16kHz, mono）與各 provider 要求格式之間進行轉換。

#### Scenario: 格式轉換
- **WHEN** 前端送出 PCM16 音訊 chunk
- **THEN** adapter 將其轉換為目標 provider 所需格式後傳送
