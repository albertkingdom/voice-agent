## Why

現有的關鍵字規則 classifier（`backend/app/classifier/rules.py`）只能比對固定詞表，無法處理語意相近但用詞不同的查詢（如「今天會下雨嗎」未含關鍵字「天氣」卻實為 weather 查詢），導致 tool call 路由誤判。改用 embedding + 淺層分類器可提升召回率且推理成本為零（純 CPU 本地執行）。

## What Changes

- 新增 `embedding_classifier.py`：用 `intfloat/multilingual-e5-small` 將 ASR transcript（加 `"query: "` 前綴）轉為 embedding，讀取 JSON 權重以 `sigmoid(x·w + b)` 手動計算 logistic regression 機率 — runtime 僅依賴 numpy，不需 scikit-learn
- encode 與模型載入為同步 CPU-bound 操作，一律以 `asyncio.to_thread()` 執行，避免 block event loop；FastAPI startup 時發起背景 warmup task（`asyncio.create_task`）預熱模型
- 修改 `classifier/__init__.py`：匯出新 classifier 作為主路由（合入即直接切換，不做 shadow mode 並行階段）
- 新增 `backend/tools/train_classifier.py`：一次性訓練指令稿（bootstrap 階段使用），以 scikit-learn 訓練 LogisticRegression 後，將 `coef_` / `intercept_` / `classes_` 與 metadata 輸出為 `backend/app/classifier/model_weights.json` 並提交進 git
- 新增 `backend/tools/generate_training_data.py`：用 `gpt-4o-mini` + 既有 `OPENAI_API_KEY` 生成中英混合訓練資料（含至少 40% 不帶關鍵字的 paraphrase 正樣本、含關鍵字的 hard negative 負樣本、去重），並產出人工檢核 eval set `backend/data/classifier_eval.jsonl`
- 修改 `requirements.txt`：新增 `sentence-transformers`；`scikit-learn` 僅為訓練 script 依賴（標註 training-only）
- 關鍵字規則降級為 fallback：當 embedding classifier 信心度落在低信心區間（預設 `0.1 < p < 0.9`，可由 env 調整）且關鍵字匹配時才覆寫結果

## Non-Goals

（詳見 design.md Goals / Non-Goals）

## Capabilities

### New Capabilities

- `embedding-classifier`: 用語意 embedding + 淺層分類器判斷 ASR transcript 是否需要 tool call 能力

### Modified Capabilities

- `pre-routing-classifier`: 分類實作委託給 `embedding-classifier` capability，關鍵字規則改為其內部低信心 fallback

## Impact

- Affected specs: `pre-routing-classifier`
- Affected code:
  - New:
    - `backend/app/classifier/embedding_classifier.py`
    - `backend/app/classifier/model_weights.json`（訓練產物，提交進 git）
    - `backend/tools/train_classifier.py`
    - `backend/tools/generate_training_data.py`
    - `backend/data/classifier_training.jsonl`
    - `backend/data/classifier_eval.jsonl`
  - Modified:
    - `backend/app/classifier/__init__.py`
    - `backend/app/classifier/rules.py`
    - `backend/app/main.py`（startup 背景 warmup task）
    - `backend/requirements.txt`
  - Removed: (none)
