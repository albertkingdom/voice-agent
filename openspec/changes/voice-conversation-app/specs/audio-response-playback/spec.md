## ADDED Requirements

### Requirement: 音訊串流接收
系統 SHALL 將後端回傳的音訊 chunk 透過 WebSocket 即時轉發至前端，不等待完整回應。

#### Scenario: 串流播放
- **WHEN** 模型開始生成音訊回應
- **THEN** 前端在收到第一個音訊 chunk 後即開始播放，無需等待完整回應

#### Scenario: 首個 chunk 延遲
- **WHEN** session 建立後使用者送出第一句話
- **THEN** 前端應在 500ms 內收到第一個音訊 chunk

### Requirement: 音訊佇列管理
系統 SHALL 在前端維護音訊播放佇列，確保連續 chunk 無縫銜接播放。

#### Scenario: 連續播放
- **WHEN** 連續收到多個音訊 chunk
- **THEN** 前端依序加入佇列並無縫播放，不產生可聽見的間斷

#### Scenario: 網路抖動
- **WHEN** chunk 到達順序不一致或有短暫延遲
- **THEN** 前端緩衝足夠資料後再播放，避免音訊破音

### Requirement: 播放中斷
系統 SHALL 在收到中斷信號時立即停止當前音訊播放並清空佇列。

#### Scenario: 收到中斷信號
- **WHEN** 後端送出 interrupt 事件（因 barge-in 觸發）
- **THEN** 前端立即停止播放、清空音訊佇列，並在 200ms 內切換為錄音狀態
