"""Train the embedding + logistic-regression classifier and export JSON weights.

Usage (from backend/):
    python -m tools.train_classifier

Reads:
    backend/data/classifier_training.jsonl
    backend/data/classifier_eval.jsonl
Writes:
    backend/app/classifier/model_weights.json
"""

import datetime
import json
import logging
from pathlib import Path

import numpy as np
from sentence_transformers import SentenceTransformer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import precision_recall_fscore_support
from sklearn.model_selection import train_test_split

from app.classifier.rules import has_keyword_match

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)

_MODEL_NAME = "intfloat/multilingual-e5-small"
_RANDOM_SEED = 42
_DEFAULT_HIGH_CONF = 0.9
_DEFAULT_LOW_CONF = 0.1

_DATA_DIR = Path(__file__).resolve().parent.parent / "data"
_TRAINING_PATH = _DATA_DIR / "classifier_training.jsonl"
_EVAL_PATH = _DATA_DIR / "classifier_eval.jsonl"
_WEIGHTS_PATH = Path(__file__).resolve().parent.parent / "app" / "classifier" / "model_weights.json"


def _load_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        raise SystemExit(
            f"Training data not found at {path}. "
            "Run `python -m tools.generate_training_data` first."
        )
    rows = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def _encode(model: SentenceTransformer, texts: list[str]) -> np.ndarray:
    prefixed = [f"query: {t}" for t in texts]
    return np.array(model.encode(prefixed))


def _metrics(y_true: list[bool], y_pred: list[bool]) -> dict:
    precision, recall, f1, _ = precision_recall_fscore_support(
        y_true, y_pred, average="binary", zero_division=0
    )
    accuracy = sum(1 for t, p in zip(y_true, y_pred, strict=True) if t == p) / len(y_true)
    return {"accuracy": accuracy, "precision": precision, "recall": recall, "f1": f1}


def main() -> None:
    training_rows = _load_jsonl(_TRAINING_PATH)
    logger.info("Loaded %d training rows from %s", len(training_rows), _TRAINING_PATH)

    texts = [r["text"] for r in training_rows]
    labels = [bool(r["label"]) for r in training_rows]

    model = SentenceTransformer(_MODEL_NAME)
    embedding_dim = model.get_sentence_embedding_dimension()
    embeddings = _encode(model, texts)

    x_train, x_test, y_train, y_test = train_test_split(
        embeddings, labels, test_size=0.2, random_state=_RANDOM_SEED, stratify=labels
    )

    # C=20: default C=1 keeps probabilities clustered near 0.5 (embeddings are
    # unit-norm and well-separated), pushing ~100% of predictions into the
    # low-confidence band and defeating the high/low threshold mechanism.
    clf = LogisticRegression(random_state=_RANDOM_SEED, max_iter=1000, C=20.0)
    clf.fit(x_train, y_train)

    y_pred = clf.predict(x_test)
    test_metrics = _metrics(y_test, list(y_pred))
    logger.info(
        "Test set metrics: accuracy=%.3f precision=%.3f recall=%.3f f1=%.3f",
        test_metrics["accuracy"], test_metrics["precision"], test_metrics["recall"], test_metrics["f1"],
    )

    test_probs = clf.predict_proba(x_test)[:, 1]
    low_conf_mask = (test_probs > _DEFAULT_LOW_CONF) & (test_probs < _DEFAULT_HIGH_CONF)
    low_conf_ratio = float(low_conf_mask.mean())
    logger.info("Low-confidence band ratio on test set: %.1f%%", low_conf_ratio * 100)
    if low_conf_ratio > 0.3:
        logger.warning(
            "Low-confidence band ratio %.1f%% exceeds 30%% — consider adjusting thresholds or model",
            low_conf_ratio * 100,
        )

    # Eval set: compare embedding classifier vs keyword-rule classifier
    eval_rows = _load_jsonl(_EVAL_PATH)
    eval_texts = [r["text"] for r in eval_rows]
    eval_labels = [bool(r["label"]) for r in eval_rows]

    eval_embeddings = _encode(model, eval_texts)
    eval_probs = clf.predict_proba(eval_embeddings)[:, 1]
    eval_embedding_pred = [bool(p >= 0.5) for p in eval_probs]
    eval_keyword_pred = [has_keyword_match(t) for t in eval_texts]

    embedding_eval_metrics = _metrics(eval_labels, eval_embedding_pred)
    keyword_eval_metrics = _metrics(eval_labels, eval_keyword_pred)

    logger.info(
        "Eval set — embedding classifier: accuracy=%.3f precision=%.3f recall=%.3f f1=%.3f",
        embedding_eval_metrics["accuracy"], embedding_eval_metrics["precision"],
        embedding_eval_metrics["recall"], embedding_eval_metrics["f1"],
    )
    logger.info(
        "Eval set — keyword rules:       accuracy=%.3f precision=%.3f recall=%.3f f1=%.3f",
        keyword_eval_metrics["accuracy"], keyword_eval_metrics["precision"],
        keyword_eval_metrics["recall"], keyword_eval_metrics["f1"],
    )
    if embedding_eval_metrics["recall"] <= keyword_eval_metrics["recall"]:
        logger.warning(
            "Embedding classifier recall (%.3f) did not exceed keyword rules recall (%.3f) on eval set",
            embedding_eval_metrics["recall"], keyword_eval_metrics["recall"],
        )

    weights = {
        "model_name": _MODEL_NAME,
        "embedding_dim": embedding_dim,
        "coef": clf.coef_[0].tolist(),
        "intercept": float(clf.intercept_[0]),
        "classes": [bool(c) for c in clf.classes_.tolist()],
        "default_high_conf": _DEFAULT_HIGH_CONF,
        "default_low_conf": _DEFAULT_LOW_CONF,
        "trained_at": datetime.date.today().isoformat(),
        "n_samples": len(training_rows),
        "random_seed": _RANDOM_SEED,
    }
    _WEIGHTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    with _WEIGHTS_PATH.open("w", encoding="utf-8") as f:
        json.dump(weights, f, ensure_ascii=False, indent=2)
    logger.info("Wrote weights to %s (n_samples=%d, seed=%d)", _WEIGHTS_PATH, len(training_rows), _RANDOM_SEED)


if __name__ == "__main__":
    main()
