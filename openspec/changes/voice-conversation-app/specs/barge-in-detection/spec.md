## ADDED Requirements

### Requirement: Server-side Barge-in（Cloud Provider）
系統 SHALL 對使用 OpenAI Realtime 及 Gemini Live 的 session 依賴各 provider 的 server-side VAD 偵測 barge-in，不在前端額外實作語音偵測。

#### Scenario: OpenAI barge-in
- **WHEN** 模型回應期間 OpenAI server VAD 偵測到使用者說話
- **THEN** 後端收到 input_audio_buffer.speech_started 事件，立即送出 interrupt 信號至前端

#### Scenario: Gemini barge-in
- **WHEN** 模型回應期間 Gemini server VAD 偵測到使用者說話
- **THEN** 後端收到 interrupted 屬性，立即送出 interrupt 信號至前端

### Requirement: 本地模型 echo guard
若本地模型無 server-side AEC（如 GLM-4-Voice），系統 SHALL 在前端模型播放期間阻止麥克風 chunk 送往後端，避免模型自身音訊外漏進入 VAD。

> 實作備註（2026-05-01）：採用 provider-aware front-end guard（`activeProviderRef === 'glm4-local'`）。代價是該 provider 不支援 barge-in（使用者必須等回應結束或按按鈕停止）。完整 cascade 分析見 `known-issues.md` Issue #4。

#### Scenario: GLM-4-Voice mic 阻斷
- **WHEN** 使用 `glm4-local` provider 且 `AudioQueue.isPlaying() === true`
- **THEN** 前端 SHALL drop 該 mic chunk，不送出 `audio_chunk` 訊息

#### Scenario: Cloud provider 不啟用 guard
- **WHEN** 使用 OpenAI Realtime（或其他具 server-side AEC / VAD 的 provider）
- **THEN** 前端 SHALL 持續送出 mic chunk，讓 server-side VAD 可偵測 barge-in

### Requirement: 後端 Silero VAD（end-of-speech）
系統 SHALL 對本地模型 session 在後端啟用 Silero VAD，偵測使用者語音結束，作為 turn-based provider 的提交觸發。

#### Scenario: 偵測語音結束
- **WHEN** 使用者連續說話後出現 800ms 靜音
- **THEN** 後端 VAD 觸發 end-of-speech，本地 provider 將累積的 PCM buffer 打包成 WAV 送出推論請求

#### Scenario: VAD 誤判（背景噪音）
- **WHEN** 後端 VAD 對純背景噪音 chunk 偵測為非語音
- **THEN** 系統不累積該 chunk 進入 utterance buffer（pre-roll 機制只保留靜音段最後 ~300ms）

### Requirement: 中斷後狀態恢復
系統 SHALL 在 barge-in 觸發後，正確清除未完成的模型回應並切換至接收使用者新輸入的狀態。

#### Scenario: 狀態切換
- **WHEN** barge-in 觸發並停止播放
- **THEN** 系統在 200ms 內切換至聆聽狀態，等待並處理使用者的新輸入
