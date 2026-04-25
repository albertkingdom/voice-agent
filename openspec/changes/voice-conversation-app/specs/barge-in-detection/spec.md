## ADDED Requirements

### Requirement: Server-side Barge-in（Cloud Provider）
系統 SHALL 對使用 OpenAI Realtime 及 Gemini Live 的 session 依賴各 provider 的 server-side VAD 偵測 barge-in，不在前端額外實作語音偵測。

#### Scenario: OpenAI barge-in
- **WHEN** 模型回應期間 OpenAI server VAD 偵測到使用者說話
- **THEN** 後端收到 input_audio_buffer.speech_started 事件，立即送出 interrupt 信號至前端

#### Scenario: Gemini barge-in
- **WHEN** 模型回應期間 Gemini server VAD 偵測到使用者說話
- **THEN** 後端收到 interrupted 屬性，立即送出 interrupt 信號至前端

### Requirement: Client-side VAD（本地模型）
系統 SHALL 對使用 Ultravox 或 Moshi 等本地模型的 session，在前端啟用 Silero VAD（WebAssembly）偵測使用者說話，以補充 server-side VAD 不足。

#### Scenario: 本地模型 barge-in 偵測
- **WHEN** 使用本地模型且模型回應期間前端 VAD 偵測到語音
- **THEN** 前端立即停止音訊播放，並透過 WebSocket 通知後端中斷當前生成

#### Scenario: VAD 誤判（背景噪音）
- **WHEN** 前端 VAD 偵測到非語音的環境噪音
- **THEN** 系統不觸發 barge-in（Silero VAD 應正確過濾背景噪音）

### Requirement: 中斷後狀態恢復
系統 SHALL 在 barge-in 觸發後，正確清除未完成的模型回應並切換至接收使用者新輸入的狀態。

#### Scenario: 狀態切換
- **WHEN** barge-in 觸發並停止播放
- **THEN** 系統在 200ms 內切換至聆聽狀態，等待並處理使用者的新輸入
