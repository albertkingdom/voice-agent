## Context

目前 classifier（`backend/app/classifier/rules.py`）以 14 個中英文關鍵字比對 ASR transcript 來判斷是否需要 tool call。優點是零延遲、零依賴，缺點是無法處理語意相近但用詞不同的查詢。路由流程為：

```
VAD end-of-speech → Whisper ASR (~200-500ms) → classify → auto_router.resolve → start_provider
```

Whisper ASR 已經貢獻數百 ms 延遲，在 classify 步驟增加 10-20ms 對使用者體驗無影響。

## Goals / Non-Goals

**Goals:**
- 以 embedding + logistic regression 取代關鍵字規則作為主分類邏輯
- 關鍵字規則保留為低信心度時的 fallback
- 推理完全在本地 CPU 執行，不需 GPU 或外部 API，且 runtime 不依賴 scikit-learn（僅 numpy）
- 推理不 block event loop：encode 與模型載入在 worker thread 執行，startup 背景預熱
- 訓練資料 bootstrap 不須人工標記，用既有 OPENAI_API_KEY 生成
- 以離線 eval set 驗證取代 shadow mode：訓練時即報告 embedding classifier 與關鍵字規則的指標對比

**Non-Goals:**
- 不改變 ws/voice.py 的路由流程與呼叫點
- 不實作 streaming 或增量分類
- 不實作 online learning 或自動 retraining
- 不新增多分類維度（維持二元分類）
- 不做 shadow mode 並行驗證（直接切換，以離線 eval set 驗證取代）

## Decisions

### D1: Embedding model — intfloat/multilingual-e5-small

| 方案 | 語言 | Dim | 大小 | CPU 延遲 |
|---|---|---|---|---|
| `multilingual-e5-small` ⭐ | 中+英+100+語 | 384 | 120MB | ~15ms |
| `bge-m3` | 中+英+100+語 | 1024 | 300MB | ~40ms |
| `paraphrase-multilingual-MiniLM-L12-v2` | 中+英+12語 | 384 | 180MB | ~20ms |

選擇 `multilingual-e5-small`：中英混合場景專用、體積最小、速度最快，對此二元分類任務已足夠。

**注意（e5 設計要求）**：encode 前必須加 `"query: "` 前綴，且**訓練與推理兩側都要加**，否則 embedding 分布不一致會安靜地降低準確率。此要求寫入 tasks 3.1 與 4.1 的驗證條件。

### D2: 分類 head — LogisticRegression，權重以 JSON 序列化

- 比 Linear SVM 更易 interpret（輸出 calibrated probability）
- 比 RandomForest / XGBoost 更輕量（純矩陣乘法）
- 在 embedding space 線性可分的假設下準確率達 92-93%

**序列化不用 pickle**，理由：pickle 綁定 scikit-learn 版本（升版可能無法反序列化）、`pickle.load()` 可執行任意程式碼、二進位檔不適合進版控。改為：

- 訓練端（`tools/train_classifier.py`）用 scikit-learn 訓練後，將 `coef_`（384 floats）、`intercept_`、`classes_` 與 metadata（embedding 模型名、dim、預設閾值、訓練日期、資料筆數、random seed）輸出為 `backend/app/classifier/model_weights.json`（數 KB），**提交進 git**
- 推理端（`embedding_classifier.py`）讀 JSON 權重後以 `p = sigmoid(embedding · coef + intercept)` 手動計算，僅依賴 numpy，runtime image 不需安裝 scikit-learn
- 權重進版控也一併解決部署問題：container 或新環境 clone 即有可用模型，不需在部署流程中重新訓練

### D3: 信心度門檻與 fallback 策略

```
embedding + LR 權重 → p ∈ [0, 1]
     │
     ├─ p ≥ HIGH_CONF → 直接採用結果（高信心）
     ├─ p ≤ LOW_CONF  → 直接採用結果（高信心反向）
     └─ else          → 若關鍵字 match → tool_call=True
                          否則 → p ≥ 0.5
```

閾值由環境變數設定：`CLASSIFIER_HIGH_CONF`（預設 `0.9`）、`CLASSIFIER_LOW_CONF`（預設 `0.1`）。`LOW_CONF < p < HIGH_CONF` 的中間區間為低信心地帶，由關鍵字規則 override。訓練 script 須報告 test set 中落在低信心區間的樣本比例，供調整閾值參考（若比例過高，如 >30%，表示閾值或模型需調整）。

### D4: 資料生成 — gpt-4o-mini via existing OPENAI_API_KEY

- 每類各生成 ~300 句中英混合樣本（tool_call=True / False）
- **正樣本中至少 40% 不得包含任何 `_TOOL_CALL_KEYWORDS` 關鍵字**（語意 paraphrase，如「今天會下雨嗎」「東京現在很熱嗎」）— 這是本 change 的核心動機，若正樣本全圍繞關鍵字生成，LR 學到的只是關鍵字的 embedding 版本
- **負樣本需包含 hard negatives**：含關鍵字但實為閒聊的句子（如「我昨天沒時間出門」「我不想找藉口」）
- 生成後 dedup：完全重複與 strip/lower 正規化後重複皆移除
- 另生成 eval set `backend/data/classifier_eval.jsonl`（~50 筆人工檢核的 tricky cases，與訓練資料不重疊），供訓練 script 做 embedding vs 關鍵字規則的指標對比
- 總成本約 650 句 × 30 tokens × $0.15/M ≈ $0.003

### D5: 模型部署與載入 — HuggingFace cache + 背景 warmup

- 使用 `sentence-transformers` 的預設 caching 機制，首次啟動時自動下載到 `~/.cache/huggingface/`。Docker volume 可掛載 cache 目錄加速 container 重啟。
- **encode 與模型載入為同步 CPU-bound 操作，不得在 event loop 上直接執行**：`classify()` 內以 `asyncio.to_thread()` 包住 encode 與 lazy 初始化，否則首次載入（~2s）會 block 所有 WS 連線。
- FastAPI startup 時以 `asyncio.create_task()` 發起背景 warmup task 預熱模型：不 block startup，也不讓第一個使用者承受載入延遲。若 warmup 尚未完成即有請求進來，lazy loading 路徑（含 to_thread）仍能正確處理。

## Implementation Contract

### Behavior

新 classifier 在 `classify(transcript)` 呼叫點的行為：

| 情境 | 結果 |
|---|---|
| ASR transcript 包含「查一下天氣」、「搜尋新聞」等語意 | tool_call=True |
| ASR transcript 為「今天會下雨嗎」等無關鍵字但語意為查詢 | tool_call=True（embedding 主邏輯） |
| ASR transcript 為「你好」、「講個笑話」等閒聊 | tool_call=False |
| Embedding classifier 信心度低但仍含關鍵字 | tool_call=True（fallback） |
| 模型載入失敗、`model_weights.json` 缺失或例外 | tool_call=True（safe fallback） |

### Interface / data shape

```python
# backend/app/classifier/embedding_classifier.py

class EmbeddingClassifier:
    def __init__(self, model_name: str = "intfloat/multilingual-e5-small",
                 weights_path: Path = ...):  # model_weights.json
        # 不在 __init__ 載入模型（lazy）；讀取閾值 env

    async def warmup(self) -> None:
        # 供 startup 背景 task 呼叫：to_thread 載入 SentenceTransformer 與 JSON 權重

    async def classify(self, transcript: str) -> RequiredCapabilities:
        # 1. await asyncio.to_thread(encode, "query: " + transcript) → 384-dim embedding
        # 2. p = sigmoid(embedding @ coef + intercept)  # numpy，無 sklearn
        # 3. Apply threshold（env 可調）+ keyword fallback logic
        # 4. Return RequiredCapabilities(tool_call=...)
```

修改 `backend/app/classifier/__init__.py`：

```python
from app.classifier.embedding_classifier import EmbeddingClassifier

_classifier = EmbeddingClassifier()

async def classify(transcript: str) -> RequiredCapabilities:
    return await _classifier.classify(transcript)
```

`backend/app/main.py` startup 加入 `asyncio.create_task(_classifier.warmup())`。

`rules.py` 中的 `_TOOL_CALL_KEYWORDS` 保留，原 `classify()` 改為純比對 helper `has_keyword_match(transcript: str) -> bool`，只供 embedding classifier 內部呼叫。

### Weights file format

```json
// backend/app/classifier/model_weights.json（提交進 git）
{
  "model_name": "intfloat/multilingual-e5-small",
  "embedding_dim": 384,
  "coef": [0.0123, ...],
  "intercept": -0.456,
  "classes": [false, true],
  "default_high_conf": 0.9,
  "default_low_conf": 0.1,
  "trained_at": "2026-07-06",
  "n_samples": 600,
  "random_seed": 42
}
```

### Training data format

```
backend/data/classifier_training.jsonl（提交進 git）
backend/data/classifier_eval.jsonl（提交進 git，~50 筆人工檢核 tricky cases）

{"text": "今天天氣如何", "label": true}
{"text": "今天會下雨嗎", "label": true}
{"text": "你好", "label": false}
{"text": "我昨天沒時間出門", "label": false}
```

### Failure modes

- `sentence-transformers` 套件未安裝 → `ImportError` → `classify()` catch exception → safe fallback `tool_call=True`
- Embedding model 下載失敗 → `OSError` → safe fallback
- `model_weights.json` 不存在或格式錯誤 → `FileNotFoundError` / `KeyError` → safe fallback
- 以上皆 log WARNING
- 訓練資料生成時 gpt-4o-mini API 失敗 → retry 2 次後跳過該樣本並 log WARNING

### Acceptance criteria

1. 於 `backend/` 目錄執行 `python -m tools.train_classifier` 成功產出 `app/classifier/model_weights.json`
2. 於 `backend/` 目錄執行 `python -m tools.generate_training_data` 成功產出 `data/classifier_training.jsonl` 與 `data/classifier_eval.jsonl`
3. 現有 backend 測試（含 test_openai_tools.py）全部通過
4. `train_classifier.py` 對 eval set 同時報告 embedding classifier 與關鍵字規則的 accuracy / precision / recall / F1 對比，且 embedding classifier 召回率高於關鍵字規則

### Scope boundaries

**In scope:**
- 替換 classifier 實作（不改變呼叫端介面）
- 一次性訓練 script 與訓練資料生成 script
- startup 背景 warmup task（main.py 僅加一行 create_task）

**Out of scope:**
- 修改 routing 流程或 `ws/voice.py`
- 新增 provider 或 tool
- WebSocket 協議變更

## Risks / Trade-offs

| Risk | Mitigation |
|---|---|
| Embedding model 載入時間 ~2s 影響首次請求 | startup 背景 warmup task 預熱；lazy loading 路徑以 `asyncio.to_thread()` 執行，不 block event loop |
| SentenceTransformer encode 為同步 CPU-bound（~15ms） | 以 `asyncio.to_thread()` 包住；已在 Whisper ASR（數百 ms）之後，對使用者無感 |
| 訓練資料分布與實際 traffic 不一致 | eval set 含 tricky cases 離線驗證；`classifier_decision` observability log 收集實際 traffic，可定期手動 retrain |
| multilingual-e5-small 需要 prefix（"query: "） | 訓練與推理兩側統一加前綴，寫入 tasks 3.1 / 4.1 驗證條件與單元測試 |
| 訓練/推理權重格式不同步（JSON 手寫 sigmoid） | metadata 內含 embedding_dim 與模型名，載入時驗證維度一致，否則 safe fallback |

## Migration Plan

直接切換（無 shadow 階段）：

1. 實作程式碼 + 跑 `generate_training_data.py` + `train_classifier.py`，確認 eval set 指標達標（acceptance criteria #4）
2. `model_weights.json` 與訓練資料一併提交，與程式碼同一 PR 合入 main branch
3. 合入即生效：`classifier/__init__.py` 直接委託 embedding classifier
4. 關鍵字 `rules.py` 保留為低信心 fallback 與例外 safe fallback，未來可考慮 deprecated
5. 上線後以 `classifier_decision` log 觀察分類分布，必要時手動 retrain 並更新 `model_weights.json`

## Open Questions

- 是否要加一個簡易的 CLI 工具可在 production 直接 evaluate classifier？（可作為後續 change）
