# GLM-4-Voice Known Issues

## 1. AudioDecoder 爆雜訊 (Noise Burst)

**症狀**：GLM 回答前段（首 block）出現大聲雜訊，常與正常語音重疊。穩定復現於 reference audio 啟用後仍存在。

**實測數據**（2026-05-01 dump 分析）：
- 正常 chunk：peak=0.21–0.37、rms=0.03–0.04
- 爆音 chunk：peak=1.000（clipping 飽和）、rms=0.122（4× 正常）
- text 正常無亂碼 → 純 audio decode 端問題，非 Issue #4 cascade

**根本原因（已確認）**：
1. **Flow Matching cold-start**：每次推論從隨機噪聲初始化 → 不同 seed 收斂到不同品質的 mel，偶發發散
2. **HiFT generator 未 warm up**：CUDA kernel / 內部 buffer 第一次推論需要初始化
3. **首 block 太短（50 tokens ≈ 4s）**：HiFT 在短 mel 上 boundary artifact 較明顯
4. **舊 `peak > 1.5` 守衛無效**：clipping 卡 1.0，永遠不觸發

**修法決策（2026-05-01）**：採用 **選項 2 + 選項 1 組合**

### 選項 2：啟動時 warm up decoder（治本）
在 `load_models()` 結尾跑一次 dummy `token2wav`，讓 CUDA kernel 與內部 buffer 先初始化。之後正式請求都不是 cold start。

- ✅ 完全消除「第一次特別不穩」現象
- ✅ 副作用很小（啟動慢 1–2 秒）

### 選項 1：固定 random seed（穩定首 block）
每次 `_decode` 前 `torch.manual_seed(固定值)`。Flow model 從同一噪聲起點推論 → 每次收斂到相同 mel → 不穩定種子可一次性篩掉。

- ✅ 程式碼 1 行
- ⚠️ 副作用：不同次回應的微觀變化消失（但音色已由 reference audio 固定，影響不大）

### 替代守衛：clipping + 高 RMS 雙條件偵測（保險，已實作）
若上述根因修法未完全消除偶發爆音，`_decode` 仍保留新偵測：`peak >= 0.99 AND rms > 0.15` 時丟棄該 block 但**不 abort 整段生成**（與舊 `_noise_detected → cancel_event` 行為不同）。

### 未採用（暫緩）的替代方案
- **選項 3**：放大首 block size [50→100]。代價：TTFT 增加 ~0.5s，影響使用者感受
- **選項 4**：增加 flow matching 推論步數。需研究 AudioDecoder 內部 API
- **選項 5**：換更長 reference audio。等選項 1+2 不夠時再評估

---

## 2. Echo Loop → 亂回答

**症狀**：雜訊播放後，GLM 開始「亂回答」。  
**根本原因**：
1. 喇叭播出雜訊
2. 麥克風收到回音（前端 `echoCancellation: true` 但 AEC 無法在極短時間內適應突然爆出的 noise burst）
3. `GLM4VoiceProvider.send_audio()` 無防護，VAD 偵測到「語音」
4. 把雜訊音頻送進 GLM → GLM 生成無意義回應

**建議修法（後端 VAD guard）**：
```python
# glm4_voice.py send_audio()
async def send_audio(self, chunk: bytes) -> None:
    # 模型還在生成或播放冷卻期間，忽略麥克風輸入
    if self._request_task and not self._request_task.done():
        return
    if time.monotonic() < self._vad_blocked_until:
        return
    ...
```

在 `_call_glm` 的 `audio_chunk` 事件裡估算播放時間，延後 `_vad_blocked_until`：
```python
# 每次送出 pcm16 時，估算播完時間 + 0.5s buffer
samples = len(pcm16) // 2
duration_s = samples / 24000
self._vad_blocked_until = max(self._vad_blocked_until, time.monotonic() + duration_s + 0.5)
```

---

## 3. 音色不一致（每次回答音色不同）

**症狀**：每一次 GLM 的回答聲音音色不同。  
**根本原因**：`token2wav()` 的 `prompt_feat` 預設為空 tensor（全零），AudioDecoder 的 flow model 每次從不同的 random noise seed 生成，音色不固定。

**已嘗試的修法**：
- 把前一個 block 的 mel output 當作下一個 block 的 `prompt_feat`（mirror `stream_inference`）
- **結果**：引入雜訊，已 revert

**正確修法（需要 reference audio）**：
1. 準備一段 5~10 秒乾淨語音 WAV（目標音色）
2. 啟動時用 `WhisperVQEncoder` 提取 `prompt_token`，用 mel spectrogram 提取 `prompt_feat`
3. 每次 `token2wav()` 傳入固定的 `prompt_token` + `prompt_feat`

---

## 4. 連續雜訊爆音 + 對話脫軌（與 Issue #1 / #2 加重版）

**症狀**：GLM 回答幾輪後突然出現**連續的大聲雜訊**（不是短促 click，是持續一段時間的 garbage 音訊），同時模型開始亂回答、聽不懂使用者問題，後續對話無法恢復。

### 專業說法

**根因為 input contamination → model instability，雜訊與亂回答是同源症狀，不是因果關係。**

整個 cascade：
1. **Echo / 環境雜音進入麥克風**：`frontend/src/audio/AudioRecorder.ts` 的 `onChunk` 無條件每 100ms 送 `audio_chunk`；`backend/app/providers/glm4_voice.py:53` 的 `send_audio` 也無守衛，模型在說話時麥克風 chunk 照樣餵進 Silero VAD。
2. **VAD 誤觸發**：模型自己的聲音漏進麥克風（喇叭外漏 / 耳機洩音 / 房間反射）+ 環境雜訊被當成 user speech，silence end → `_trigger_request` 把這段污染音訊送進 GLM。
3. **Speech tokenizer 產生 OOD tokens**：WhisperVQEncoder 把這段非語意音訊編成 audio tokens，落在 GLM 訓練資料分布之外。
4. **GLM 進入不穩定 hidden state**：對 OOD speech tokens，GLM 生成 token 時 logits 失焦，**文字部分**變成不連貫的「亂回答」，**audio token 部分**輸出落在 codebook 邊緣的 token id。
5. **AudioDecoder (flow + HiFT) 對 OOD audio token 反應劇烈**：產生持續的 garbage 波形。Issue #1 的 `peak > 1.5` 守衛只擋極端 spike，amplitude ~1.0 的連續 noise 會通過守衛被送到前端。
6. **History 污染**：`ws/voice.py:67` 的 `on_turn_end` 把這段亂回答的 text 寫入 `session.add_turn("assistant", ...)`，下一輪 prompt 帶著這個壞 context，GLM 更難回到正軌 → 對話永久脫軌。

### 簡單說法

模型在講話時，麥克風會聽到模型自己的聲音（即使戴耳機也會漏一點）。系統沒有「現在是模型在講話，不要收音」的判斷，把這段聲音當成使用者在講話，送回給模型「請回答這段話」。但這段聲音對模型來說是無意義的雜訊，模型在 confused 狀態下產出的回答也是亂的——**文字**變成胡言亂語（亂回答），**聲音**變成持續的雜音（爆音）。更糟的是這段亂回答會被存進對話紀錄，下一輪模型看到亂掉的紀錄，更不可能回正常，就一路歪掉。

簡單比喻：像是把麥克風對著喇叭，喇叭播什麼麥克風就收什麼，互相迴授，越演越烈。

### 推薦修法

**修法重心：阻斷麥克風→模型的 echo 路徑（Layer 2），而不是修音訊處理。**

之前以為的「重採樣 click 引發 echo」假設不成立——使用者描述是連續雜訊不是 click，所以 resample 不是主因。先做下面這一個修法就夠了：

**前端靜音（首選，已實作為 provider-aware guard）**
- 位置：`frontend/src/components/VoiceSession.tsx`
- 邏輯：`recorder.onChunk` 當 **active provider 是 `glm4-local`** 且 `queueRef.current?.isPlaying()` 為 true 時不送 `audio_chunk`。OpenAI Realtime 不啟用此 guard，讓 server-side VAD 可偵測 barge-in。
- Provider 由 `session_started` / `model_info` 事件帶回 `activeProviderRef`
- 優點：GLM echo 物理上不可能進到後端；OpenAI barge-in 不受影響
- 缺點：GLM 模式下完全擋掉 barge-in（模型講話中無法用語音打斷，要按按鈕）— 因為 GLM 本身不支援 server-side barge-in，這個限制不可避免

**後端 cooldown（替代方案，保留 barge-in）**
- 位置：`backend/app/providers/glm4_voice.py`
- 邏輯：加 `_vad_blocked_until: float` 時間戳。模型回答期間 + 最後 chunk 預估播完 +0.5s 內，`send_audio` 直接 return
- 優點：silence gap 仍可 barge-in
- 缺點：連續說話中段無法打斷；cooldown 時長要調

**附加保險**：`history` 污染防護——若一輪 assistant text 為空字串或長度異常短/異常長，不寫入 `session.add_turn`，避免污染擴散。

---

## 6. 對話記憶失效（GLM 不記得前幾句）

**症狀**：連續對話中，第二輪以後 GLM 表現像是新對話，不記得使用者剛問過什麼、自己剛回答過什麼。

**根本原因（兩個獨立 bug）**：

### Bug 6a：history 被 snapshot 凍結
`backend/app/ws/voice.py` 的 `_start_provider` 在 session 啟動瞬間呼叫 `session.history_dicts()` 並把結果傳給 provider，provider 把它存進 `self._config.history`。**之後 session 累積的 turns 不會再回流到 provider**，所以每輪 `_call_glm` 都用 session 啟動瞬間（空 list）的 history。

### Bug 6b：使用者那輪從不寫入 history
`session.add_turn` 只在 `on_turn_end` 被呼叫，內容是 assistant 的 text。**使用者那輪是語音、沒有對應的 text**，所以從來沒有 user role 進到 history。即使修了 6a，GLM 看到的 history 也只有 assistant 的回答、沒有相應的 user 提問，turn 結構是壞的。

**修法**：

### Bug 6a 修法：把 history 改成 live reference
讓 `SessionConfig.history` 從 snapshot 改為 callable（或 list 引用），provider 每次發請求前重新讀。最直接：把 `session` 物件本身傳給 provider，provider 在 `_call_glm` 內呼叫 `session.history_dicts()`。

### Bug 6b 修法：使用者那輪用 placeholder
沒有本地 ASR 的情況下，每次 `_trigger_request` 後在 session 加上 `add_turn("user", "[語音]")` 維持 turn 結構，GLM 至少能看出「過去有過互動」。
- 限制：模型不知道使用者過去具體問了什麼
- 未來改進：整合 Whisper / Breeze-ASR 把使用者語音轉文字後再寫入

---

## 7. 回答結尾被裁掉（最後一句聽不到）

**症狀**：GLM 回答到一半就結束播放，最後 1–2 句話被裁掉。文字 log 裡的 `text` 是完整的，但 audio chunks 比文字應該對應的時長短。

**實測**（2026-05-01）：
- text 199 字、audio 共 4 chunks ≈ 27.8 秒
- 中文 199 字正常語速 ≈ 50–60 秒
- audio 短了將近一半

**根本原因（已確認 2026-05-01）**：**`max_new_tokens=500` 太低**，audio + text token 加總到 500 上限後 generation 被切斷。

實測數據：
- text tokens: 112
- audio tokens: 388（3 完整 block + 88 finalize leftover）
- 加總 = 500（剛好等於上限）

audio 一秒 ≈ 12.5 tokens、text 一字 ≈ 1 token，所以同樣被截在中間時 audio 才 30 秒，text 已 183 字（讀完要 ~52 秒）。聽起來就是「最後一段被裁掉」。

**修法**：`glm4_voice.py` payload `max_new_tokens` 從 500 提高到 2000（允許約 120 秒語音，足夠正常單輪對話）。

**未來改進方向**：
- 動態調整：根據 history 長度調 max_new_tokens
- 若仍偶發 audio/text 不對齊 → 研究 `_build_prompt` 用 `streaming` 而非 `streaming_transcription`

---

## 5. 已修復的問題

| 問題 | 修法 |
|------|------|
| Waveform 提早停止（audio 還在播但波形消失） | `turn_end` 時若 `AudioQueue.isPlaying()` 則不切換 state，等 `onPlaybackEnd` 觸發 |
| IDLE_TIMEOUT 30s 提早斷線 | 改為 120s |
| Session history 存空字串 | `done` 事件的 `text` 存入 `session.add_turn("assistant", text)` |
| VAD 接收到 4096-sample chunk 崩潰 | `silero.py` 拆分成 512-sample window 逐一處理 |
| Decoder thread crash 導致 response 卡死 | `_decoder_worker` 加 try/except + finally 確保 `_decode_done` 永遠被 set |
| AudioDecoder 爆雜訊（Issue #1） | `BLOCK_SIZE_LIST = [50,100,150,150,150]`；`_decode()` 加振幅截斷 `peak > 1.5` → discard |

---

## 9. 設計決策記錄

### Issue #2 Echo Loop — 暫緩實作

**背景**：Issue #2 的後端 VAD cooldown guard（`_vad_blocked_until`）是為喇叭使用場景設計的——麥克風會收到喇叭回音，AEC 來不及適應突發 noise burst，導致 Silero VAD 誤觸發。

**為何前端 AEC 不夠**：`AudioRecorder.ts` 的 `onChunk` 無條件每 100ms 送出音訊，完全不看 AudioQueue 播放狀態。瀏覽器的 `echoCancellation: true` 是 WebRTC 信號處理層（學習聲學路徑後相減），無法應對突發 noise burst，且不阻止音訊繼續送往後端。

**決策**：目前測試環境使用耳機麥克風，物理上不存在回音路徑，Issue #2 不會復現。加上 `_vad_blocked_until` 在模型持續說話時會一直延後，會阻礙 barge-in（打斷）。因此暫緩實作，待需要喇叭支援時再評估。

**若未來需要支援喇叭**，有兩個方向：
- **前端靜音**（`VoiceSession.tsx` 在 AudioQueue 播放時停止送 chunk）：最乾淨，但完全阻止 barge-in
- **後端 cooldown**（Option A：僅 `_vad_blocked_until`，不擋 request_task）：允許模型靜音間隙 barge-in，但無法在連續說話中途打斷

### Issue #3 音色不一致 — 基礎建設已就緒

`voice_bridge.py` 已實作 `_load_reference_audio()`，透過環境變數 `GLM_VOICE_REF_AUDIO` 啟用。設定一個 5–10 秒乾淨語音 WAV 路徑後，每次 `token2wav()` 會傳入固定的 `prompt_token` + `prompt_feat`，音色會固定為參考音檔的聲線。未設定此環境變數時行為與原本相同（每次隨機音色）。
