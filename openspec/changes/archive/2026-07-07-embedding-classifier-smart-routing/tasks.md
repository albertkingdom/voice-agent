## 1. 訓練資料生成

- [x] 1.1 Training data generation（D4: 資料生成 — gpt-4o-mini via existing OPENAI_API_KEY）— 新增 `backend/tools/generate_training_data.py`（含 `backend/tools/__init__.py`）：產生每類 ~300 句中英混合樣本，輸出 JSONL 到 `backend/data/classifier_training.jsonl`。生成策略（D4）：(a) 正樣本中至少 40% 不包含任何 `_TOOL_CALL_KEYWORDS` 關鍵字（語意 paraphrase，如「今天會下雨嗎」）；(b) 負樣本包含 hard negatives：含關鍵字但實為閒聊的句子（如「我昨天沒時間出門」）；(c) 生成後 dedup（完全重複與 strip/lower 正規化後重複皆移除）。API 失敗 retry 2 次後跳過該樣本並 log WARNING。驗證：於 `backend/` 執行 `python -m tools.generate_training_data` 後 JSONL 包含至少 500 筆、格式為 `{"text": "...", "label": true/false}`、無重複樣本，script 輸出「正樣本無關鍵字比例」統計且 ≥ 40%
- [x] 1.2 Training data format 與 label 正確性 — gpt-4o-mini prompt 明確指定 tool_call=True / False 類別定義。驗證：隨機抽樣 20 筆人工檢視 label 正確性（含至少 5 筆無關鍵字正樣本與 3 筆 hard negative）
- [x] 1.3 Eval set — 生成 `backend/data/classifier_eval.jsonl`：~50 筆人工檢核的 tricky cases（無關鍵字正樣本、含關鍵字 hard negative 各佔一定比例），與訓練資料不重疊。驗證：script 檢查 eval set 與 training set 的 text 欄位交集為空；人工逐筆檢核 50 筆 label

## 2. 相依套件與模型部署（HuggingFace Cache）

- [x] 2.1 在 `backend/requirements.txt` 新增 `sentence-transformers`；`scikit-learn` 以註解標註為 training-only 依賴（僅 `tools/train_classifier.py` 使用，runtime 推理不 import）。驗證：`pip install -r requirements.txt` 成功安裝且無衝突；`grep -r "sklearn\|scikit" backend/app/` 無任何 runtime import
- [x] 2.2 D1: Embedding model — intfloat/multilingual-e5-small — 確認在 container 中可下載並載入 HuggingFace cache。驗證：執行 `python -c "from sentence_transformers import SentenceTransformer; m = SentenceTransformer('intfloat/multilingual-e5-small'); print(m.get_sentence_embedding_dimension())"` 回傳 384

## 3. Embedding Classifier 實作

- [x] 3.1 Embedding-based classification + Low-confidence fallback to keyword rules + Configurable confidence thresholds（D1: embedding model、D3: 信心度門檻與 fallback 策略）— 實作 `backend/app/classifier/embedding_classifier.py`：
  - `EmbeddingClassifier.classify(transcript)` 接收 ASR transcript
  - encode 前加 `"query: "` 前綴（e5 設計要求，D1），encode 呼叫以 `asyncio.to_thread()` 執行，不在 event loop 上直接跑
  - 讀取 `model_weights.json` 的 coef / intercept，以 `p = sigmoid(embedding @ coef + intercept)` 計算機率（numpy，不依賴 scikit-learn），載入時驗證 embedding_dim 與權重維度一致
  - 閾值由 env 讀取：`CLASSIFIER_HIGH_CONF`（預設 0.9）、`CLASSIFIER_LOW_CONF`（預設 0.1）
  - 高信心區間（p ≥ HIGH_CONF 或 p ≤ LOW_CONF）直接採用結果
  - 低信心區間（LOW_CONF < p < HIGH_CONF）且關鍵字 match → tool_call=True
  - 低信心區間且無關鍵字 → p ≥ 0.5 判斷
  - 驗證：單元測試覆蓋 Embedding-based classification、Low-confidence fallback to keyword rules、請求能力分類 三種主情境；測試斷言 encode 輸入以 `"query: "` 開頭；測試以自訂 env 閾值驗證可設定性

- [x] 3.2 Model loading failure safe fallback（design Failure modes）— 實作例外處理：
  - SentenceTransformer 載入失敗（ImportError / OSError）→ 回傳 `RequiredCapabilities(tool_call=True)` 並 log WARNING
  - `model_weights.json` 不存在（FileNotFoundError）或格式錯誤（KeyError / 維度不符）→ 同上 safe fallback
  - encode 或機率計算例外 → 同上 safe fallback
  - 驗證：mock 模型載入拋錯、mock 權重檔缺失，assert classify() 回傳 tool_call=True 且 log 含 WARNING

- [x] 3.3 Non-blocking inference and warmup（D5: 模型部署與載入 — HuggingFace cache + 背景 warmup）— SentenceTransformer 與 JSON 權重在首次 `classify()` 呼叫時初始化（初始化本身在 `asyncio.to_thread()` 中執行），非 import 時；另實作 `async def warmup()`，並在 `backend/app/main.py` startup 以 `asyncio.create_task(_classifier.warmup())` 發起背景預熱（不 block startup）。驗證：import module 後 model object 為 None；startup 後 warmup task 完成載入；測試模擬載入期間（to_thread 內 sleep）event loop 仍可處理其他 coroutine

- [x] 3.4 Interface / data shape + 請求能力分類（design Behavior 表）— `EmbeddingClassifier` 暴露 `async def classify(transcript: str) -> RequiredCapabilities` 方法。修改 `backend/app/classifier/__init__.py` 匯出新的 `classify()` 委託給 `EmbeddingClassifier`（合入即直接切換，無 shadow 階段），滿足 pre-routing-classifier「請求能力分類」requirement 的委託行為。驗證：`from app.classifier import classify; result = await classify("今天天氣")` 回傳 `RequiredCapabilities(tool_call=True)`

## 4. 分類器訓練（D2: LogisticRegression Head，JSON 權重）

- [x] 4.1 Classifier training script（D2: 分類 head — LogisticRegression，權重以 JSON 序列化；輸出格式見 design Weights file format）— 實作 `backend/tools/train_classifier.py`：
  - 載入 `backend/data/classifier_training.jsonl`，缺失時以明確錯誤訊息 exit
  - encode 前加 `"query: "` 前綴（與推理端一致，D1）
  - Split 80/20 train/test，random seed 固定為 42
  - SentenceTransformer encode → 384-dim vectors
  - 訓練 LogisticRegression（D2，random seed 固定為 42）
  - 輸出 test set 的 accuracy / precision / recall / F1，以及落在低信心區間（LOW_CONF < p < HIGH_CONF）的樣本比例
  - 載入 `backend/data/classifier_eval.jsonl`，對 eval set 同時報告 embedding classifier 與關鍵字規則（`has_keyword_match`）的 accuracy / precision / recall / F1 對比
  - 將 coef_ / intercept_ / classes_ 與 metadata（model_name、embedding_dim、default_high_conf、default_low_conf、trained_at、n_samples、random_seed）輸出為 `backend/app/classifier/model_weights.json`
  - 驗證：於 `backend/` 執行 `python -m tools.train_classifier` 後 model_weights.json 存在、`json.load()` 可讀且含上述全部欄位；報告顯示 embedding classifier 在 eval set 上召回率高於關鍵字規則；訓練 log 記錄資料筆數與 seed

- [x] 4.2 權重與資料進版控 — `backend/app/classifier/model_weights.json`、`backend/data/classifier_training.jsonl`、`backend/data/classifier_eval.jsonl` 皆提交進 git（不加入 .gitignore）；確認 repo 內無任何 `.pkl` 產物。驗證：`git status` 顯示三個檔案可追蹤；`git ls-files "*.pkl"` 為空

## 5. 關鍵字規則降級為 Fallback

- [x] 5.1 修改 `backend/app/classifier/rules.py`：將 `classify()` 改為純關鍵字比對 helper 函式 `has_keyword_match(transcript: str) -> bool`，供 `embedding_classifier.py` 內部在低信心區間呼叫（`_TOOL_CALL_KEYWORDS` 詞表保留不動）。驗證：`from app.classifier.rules import has_keyword_match; has_keyword_match("查天氣")` 回傳 True、`has_keyword_match("哈囉")` 回傳 False

- [x] 5.2 確保現有測試全部通過（scope boundaries）。驗證：`cd backend && python -m pytest tests/ -v` 全部 green

## 6. 端到端驗證（Acceptance Criteria）

- [x] 6.1 完整 pipeline 測試：generate_training_data → train_classifier → 啟動 backend → WS 連線測試 routing。驗證：WebSocket 送「查一下天氣」後路由至 openai provider；送「今天會下雨嗎」（無關鍵字）後路由至 openai provider；送「你好」後路由至 glm4-local（若 local 健康）

- [x] 6.2 Classification decision logging（observability）— 在 `EmbeddingClassifier` 中加入分類決策 log：每次分類記錄 `transcript`、`p`、`result`、`keyword_fallback_triggered`。驗證：log line 格式為 `classifier_decision transcript=... p=... result=... keyword_fallback=...`，上線後可用於觀察分類分布與後續 retrain 素材
