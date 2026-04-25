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
系統 SHALL 提供 Ultravox 與 Moshi 的 adapter 實作，支援連接本地部署的模型服務。

#### Scenario: 本地模型連線
- **WHEN** 選擇本地 provider 並提供有效的 endpoint URL
- **THEN** 系統連接本地模型服務並建立語音 session

#### Scenario: 本地模型無法連線
- **WHEN** 本地模型服務未啟動或 endpoint 無效
- **THEN** 系統回傳連線失敗錯誤，建議使用者確認服務狀態

### Requirement: Audio 格式處理
系統 SHALL 負責在統一的內部格式（PCM16, 16kHz, mono）與各 provider 要求格式之間進行轉換。

#### Scenario: 格式轉換
- **WHEN** 前端送出 PCM16 音訊 chunk
- **THEN** adapter 將其轉換為目標 provider 所需格式後傳送
