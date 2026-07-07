## ADDED Requirements

### Requirement: Embedding-based classification

The system SHALL use a SentenceTransformer embedding model (`intfloat/multilingual-e5-small`) followed by logistic regression weights loaded from a JSON file to determine whether the ASR transcript requires tool call capability. Inference SHALL NOT depend on scikit-learn at runtime: the probability SHALL be computed as `sigmoid(embedding · coef + intercept)` using numpy. The transcript SHALL be prefixed with `"query: "` before encoding (e5 model requirement), consistently with how training data was encoded.

#### Scenario: Successful classification

- **WHEN** ASR transcript is passed to the classifier
- **THEN** the system encodes `"query: " + transcript` into a dense embedding vector using `intfloat/multilingual-e5-small`
- **THEN** the system computes probability p from the JSON weights via sigmoid
- **THEN** the system returns `RequiredCapabilities(tool_call=True)` if p >= HIGH_CONF, or `RequiredCapabilities(tool_call=False)` if p <= LOW_CONF (defaults: HIGH_CONF=0.9, LOW_CONF=0.1)

##### Example: high confidence cases (default thresholds)

| Transcript | p score | Expected result |
|---|---|---|
| "查一下今天天氣" | p >= 0.9 | tool_call=True |
| "今天會下雨嗎" (no keyword) | p >= 0.9 | tool_call=True |
| "幫我搜尋python教學" | p >= 0.9 | tool_call=True |
| "你好" | p <= 0.1 | tool_call=False |
| "講個笑話" | p <= 0.1 | tool_call=False |

### Requirement: Configurable confidence thresholds

The confidence thresholds SHALL be configurable via environment variables `CLASSIFIER_HIGH_CONF` (default `0.9`) and `CLASSIFIER_LOW_CONF` (default `0.1`).

#### Scenario: Custom thresholds via environment

- **WHEN** `CLASSIFIER_HIGH_CONF=0.8` and `CLASSIFIER_LOW_CONF=0.2` are set
- **THEN** the classifier applies the direct-decision zones at p >= 0.8 and p <= 0.2
- **AND** the low-confidence fallback zone becomes 0.2 < p < 0.8

### Requirement: Low-confidence fallback to keyword rules

When the embedding classifier confidence is in the intermediate range (LOW_CONF < p < HIGH_CONF), the system SHALL fall back to the existing keyword rule set (`has_keyword_match`). If any keyword matches, the result SHALL be `tool_call=True`; otherwise the result SHALL be based on p >= 0.5.

#### Scenario: Low confidence with keyword match

- **WHEN** embedding classifier returns LOW_CONF < p < HIGH_CONF
- **AND** the transcript contains any keyword from the keyword rule set
- **THEN** the system returns `RequiredCapabilities(tool_call=True)`

#### Scenario: Low confidence without keyword match

- **WHEN** embedding classifier returns LOW_CONF < p < HIGH_CONF
- **AND** the transcript contains no keyword from the keyword rule set
- **THEN** the system returns `RequiredCapabilities(tool_call=True)` if p >= 0.5, or `RequiredCapabilities(tool_call=False)` if p < 0.5

### Requirement: Model loading failure safe fallback

If the embedding model fails to load, the weights file (`model_weights.json`) is missing or malformed (including embedding dimension mismatch), or the classifier encounters any exception, the system SHALL return `RequiredCapabilities(tool_call=True)` as a safe fallback and SHALL log the error at WARNING level.

#### Scenario: Model load failure

- **WHEN** SentenceTransformer model fails to load (network error, missing cache, OOM)
- **THEN** the system returns `RequiredCapabilities(tool_call=True)`
- **AND** the system SHALL log the error at WARNING level

#### Scenario: Weights file missing or invalid

- **WHEN** `model_weights.json` does not exist, is missing required fields, or its coefficient dimension does not match the embedding dimension
- **THEN** the system returns `RequiredCapabilities(tool_call=True)`
- **AND** the system SHALL log the error at WARNING level

### Requirement: Non-blocking inference and warmup

Model loading and embedding encoding are synchronous CPU-bound operations and SHALL NOT run directly on the event loop: `classify()` SHALL execute them via `asyncio.to_thread()`. The model SHALL be lazily initialized on first use, and the application SHALL start a background warmup task at startup (`asyncio.create_task`) so that startup is not blocked and the first user does not pay the ~2s load latency.

#### Scenario: Event loop stays responsive during model load

- **WHEN** the embedding model is being loaded (first classify call or warmup)
- **THEN** other coroutines on the event loop continue to be processed

#### Scenario: Background warmup at startup

- **WHEN** the FastAPI application starts
- **THEN** a background task begins loading the model without blocking startup
- **AND** a classify call arriving before warmup completes still succeeds via the lazy-loading path

### Requirement: Training data generation

The system SHALL provide a script (`backend/tools/generate_training_data.py`) that uses `gpt-4o-mini` via the existing `OPENAI_API_KEY` to generate a balanced set of Chinese-English training samples, plus a separate human-reviewed evaluation set.

#### Scenario: Successful generation

- **WHEN** the script is invoked
- **THEN** it generates approximately 300 samples per class (tool_call=True and tool_call=False)
- **THEN** at least 40% of positive samples (tool_call=True) contain none of the keywords in `_TOOL_CALL_KEYWORDS` (semantic paraphrases)
- **THEN** negative samples include hard negatives: sentences containing keywords that are nevertheless chit-chat (e.g. "我昨天沒時間出門")
- **THEN** duplicates (exact and strip/lower-normalized) are removed
- **THEN** it writes the results to `backend/data/classifier_training.jsonl` in JSONL format
- **AND** it reports the ratio of keyword-free positive samples

##### Example: JSONL format

```json
{"text": "今天天氣如何", "label": true}
{"text": "今天會下雨嗎", "label": true}
{"text": "你好", "label": false}
{"text": "我昨天沒時間出門", "label": false}
```

#### Scenario: Evaluation set generation

- **WHEN** the script is invoked
- **THEN** it also produces `backend/data/classifier_eval.jsonl` with approximately 50 tricky cases (keyword-free positives and keyword-containing hard negatives)
- **AND** the eval set has no text overlap with the training set

#### Scenario: API failure during generation

- **WHEN** the OpenAI API returns an error or timeout
- **THEN** the script SHALL retry up to 2 times
- **THEN** if all retries fail, the script SHALL skip that sample and continue
- **AND** the script SHALL log the failure at WARNING level

### Requirement: Classifier training script

The system SHALL provide a script (`backend/tools/train_classifier.py`) that loads the training data, encodes transcripts with the embedding model (with the `"query: "` prefix), trains a LogisticRegression classifier with a fixed random seed, and exports the weights as JSON. The script SHALL NOT serialize the model with pickle.

#### Scenario: Successful training

- **WHEN** `backend/data/classifier_training.jsonl` exists
- **THEN** the script SHALL split data into train (80%) and test (20%) sets with random seed 42
- **THEN** it SHALL train a LogisticRegression classifier with random seed 42
- **THEN** it SHALL log accuracy, precision, recall, and F1 on the test set, plus the ratio of test samples falling in the low-confidence zone (LOW_CONF < p < HIGH_CONF)
- **THEN** it SHALL evaluate both the embedding classifier and the keyword rules on `backend/data/classifier_eval.jsonl` and report their accuracy/precision/recall/F1 side by side
- **THEN** it SHALL export `coef`, `intercept`, `classes` and metadata (`model_name`, `embedding_dim`, `default_high_conf`, `default_low_conf`, `trained_at`, `n_samples`, `random_seed`) to `backend/app/classifier/model_weights.json`

#### Scenario: Training data missing

- **WHEN** `backend/data/classifier_training.jsonl` does not exist
- **THEN** the script SHALL exit with a clear error message

### Requirement: Classification decision logging

The classifier SHALL log every classification decision for observability and future retraining, in the format `classifier_decision transcript=... p=... result=... keyword_fallback=...`.

#### Scenario: Decision logged

- **WHEN** a transcript is classified
- **THEN** a log line records the transcript, probability p, final result, and whether the keyword fallback was triggered
