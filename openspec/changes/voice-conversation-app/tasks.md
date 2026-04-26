## 1. 專案初始化

- [x] 1.1 建立後端目錄結構（`backend/`）含 `Dockerfile`、`requirements.txt`
- [x] 1.2 建立 `docker-compose.yml`（backend service，volume mount + uvicorn --reload）
- [x] 1.3 確認 `.devcontainer/` 設定正確，VS Code「Reopen in Container」可進入 backend 容器
- [ ] 1.4 在容器內確認 LSP、Ruff lint、go-to-definition 正常運作
- [x] 1.5 建立前端專案（`frontend/`）：`npm create vite@latest` with React + TypeScript
- [x] 1.6 安裝前端依賴：`motion`
- [x] 1.7 建立 `.env.example` 並說明所需環境變數（API keys、本地模型 endpoint）

## 2. 後端 WebSocket 核心

- [x] 2.1 實作 FastAPI WebSocket endpoint（`/ws/voice`）
- [x] 2.2 定義前後端 WebSocket 訊息格式（`audio_chunk`, `barge_in`, `switch_model`, `end_stream`, `interrupt`, `turn_end`, `error`）
- [x] 2.3 實作 WebSocket 連線管理（建立、中斷、逾時 30 秒自動關閉）
- [x] 2.4 實作音訊格式工具：PCM16 解碼、16kHz → 24kHz 上採樣（`librosa.resample`）

## 3. Provider Adapter 介面

- [x] 3.1 定義 `VoiceProvider` ABC（`connect`, `send_audio`, `interrupt`, `disconnect`, callbacks）
- [x] 3.2 實作 `ProviderRegistry`：管理所有可用 provider 的實例化與查找
- [x] 3.3 實作 `SessionManager`：建立 session、維護對話歷史、context 截斷邏輯

## 4. Cloud Provider — OpenAI Realtime

- [x] 4.1 實作 `OpenAIRealtimeProvider`，建立 WebSocket 連線至 OpenAI Realtime API
- [x] 4.2 實作音訊 chunk 傳送（base64 PCM16）與接收
- [x] 4.3 實作 `on_interrupted` 事件監聽並轉發 interrupt 信號至前端
- [x] 4.4 實作 truncation：前端回傳 `audio_end_ms` 後，後端送 `conversation.item.truncate` 給 OpenAI
- [x] 4.5 實作 turn_end 偵測（`response.done` 事件）

## 5. 本地 Provider — Qwen2.5-Omni-3B AWQ（vLLM-Omni）

- [x] 5.1 撰寫 `docker-compose.yml`，包含 vLLM-Omni service（image: `vllm/vllm-openai`）
- [x] 5.2 設定 vLLM-Omni 啟動參數：model `Qwen/Qwen2.5-Omni-3B-AWQ`，啟用 `/v1/realtime` endpoint
- [ ] 5.3 確認 Docker container 在 M3 Max（MPS）與 RTX 4090（CUDA）上均可啟動
- [x] 5.4 確認 `OpenAIRealtimeProvider` 對接 vLLM-Omni 只需修改 `base_url`，無需額外程式碼
- [ ] 5.5 測試中文對話品質，確認夾雜英文時回應正常
- [x] 5.6 實作後端 Silero VAD，於本地模型 session 時自動啟用
- [x] 5.7 在 `ProviderRegistry` 中預留 `UltravoxProvider` stub（空實作，不執行）

## 6. Auto Model Router

- [x] 6.1 實作 `AutoModelRouter`：health check 邏輯（2 秒 timeout ping 本地 endpoint）
- [x] 6.2 實作路由決策（本地優先 → Cloud fallback → 錯誤）
- [x] 6.3 實作偏好設定讀取（`prefer_local` / `prefer_cloud`，從 `.env` 或 config 讀取）
- [x] 6.4 路由結果透明化：於 WebSocket 回傳實際使用的模型名稱

## 7. 前端基礎架構

- [x] 7.1 建立 React 應用程式骨架（`App`, `VoiceSession`, `AudioEngine` 元件）
- [x] 7.2 實作 WebSocket hook（`useVoiceSocket`）：連線、訊息收發、重連邏輯
- [x] 7.3 建立全域狀態（`session state`: idle / listening / thinking / speaking）
- [x] 7.4 引入字體：`Space Mono`（等寬）+ `Syne`（標題）via Google Fonts

## 8. 前端 UI — Audio Terminal 視覺設計

- [x] 8.1 實作主色彩系統（CSS variables：`#0a0a0a` 底色、`#00ff9d` 主色、深灰輔助）
- [x] 8.2 實作中央圓形觸發按鈕（點擊開啟/關閉麥克風），含狀態色彩動畫（idle / listening / thinking / speaking）
- [x] 8.3 實作即時音訊波形視覺化（Web Audio API `AnalyserNode`，錄音/播放各顯示對應波形）
- [x] 8.4 實作底部模型選擇器抽屜（pill badge 顯示 Cloud / 本地類型，含 Auto 選項）

## 9. 前端音訊錄製

- [x] 9.1 實作麥克風權限請求與錯誤處理
- [x] 9.2 實作 `AudioRecorder`：`getUserMedia` 開啟 `echoCancellation: true` + `noiseSuppression: true`，輸出 PCM16 16kHz chunks
- [x] 9.3 實作音訊 chunk 100ms 定時傳送至後端
- [x] 9.4 實作麥克風關閉（按下 STOP）

## 10. 前端音訊播放

- [x] 10.1 實作 `AudioQueue`：接收 base64 PCM16 chunks，解碼後加入播放佇列
- [x] 10.2 實作無縫連續播放（Web Audio API `AudioBufferSourceNode`）
- [x] 10.3 實作 interrupt 處理：收到 `{"type": "interrupt"}` 立即停止播放、清空佇列，並回傳 `audio_end_ms`（已播放毫秒數）
- [x] 10.4 確認首個 chunk 到達後 ≤ 500ms 開始播放

## 11. Barge-in 偵測

- [x] 11.1 實作 Cloud provider barge-in：監聽後端 `interrupt` 事件，200ms 內切換至 listening
- [x] 11.2 實作後端 Silero VAD：僅在使用本地模型時啟用，Cloud provider 使用各家 server-side VAD
- [x] 11.3 後端 VAD 偵測到語音時，送出 interrupt 信號至前端並呼叫 `provider.interrupt()`

## 12. 模型選擇器

- [x] 12.1 實作後端 `/api/models` endpoint，回傳可用模型清單（含健康狀態）
- [x] 12.2 前端載入模型清單，不可用模型顯示為 disabled 狀態
- [x] 12.3 實作模型切換（對話中）：結束當前 session、以新模型建立新 session、保留對話歷史
- [x] 12.4 ~~實作 API key 輸入提示~~ — 移除，API key 完全由後端 `.env` 管理，前端不傳送 key
- [x] 12.5 實作 localStorage 持久化：記住上次選擇的模型

## 13. Open-mic 重構

- [x] 13.1 前端：按鈕改為 toggle（開啟/關閉麥克風），麥克風持續開啟期間音訊持續串流
- [x] 13.2 前端：`turn_end` 後切回 `listening`（不關麥克風），`stop` 才切回 `idle`
- [x] 13.3 前端：移除 API key 相關 UI（`ModelSelector` 的 key 輸入對話框）
- [x] 13.4 後端：`start_session` / `switch_model` 移除 `api_key` 欄位，改由 `.env` 取得
- [x] 13.5 後端：移除 `end_of_speech()` 自動呼叫（server VAD 自動觸發回應）

## 14. 整合測試

- [ ] 13.1 端到端測試：OpenAI Realtime — 開始對話 → 說話 → 收到回應 → 播放
- [ ] 13.2 端到端測試：Ultravox 本地 — 相同流程
- [ ] 13.3 Barge-in 測試：模型說話途中打斷，確認 200ms 內切換至聆聽
- [ ] 13.4 Auto router 測試：關閉本地模型服務，確認自動 fallback 至 Cloud
- [ ] 13.5 模型切換測試：對話中切換模型，確認歷史保留
