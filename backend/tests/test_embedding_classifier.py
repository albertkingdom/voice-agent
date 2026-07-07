"""Unit tests for EmbeddingClassifier (embedding + logistic regression classifier)."""
import asyncio
import json
import logging
import time

import numpy as np
import pytest


def _write_weights(path, embedding_dim=1, coef=None, intercept=0.0):
    coef = coef if coef is not None else [1.0] * embedding_dim
    path.write_text(
        json.dumps(
            {
                "model_name": "fake-model",
                "embedding_dim": embedding_dim,
                "coef": coef,
                "intercept": intercept,
                "classes": [False, True],
                "default_high_conf": 0.9,
                "default_low_conf": 0.1,
                "trained_at": "2026-07-06",
                "n_samples": 10,
                "random_seed": 42,
            }
        ),
        encoding="utf-8",
    )


class FakeModel:
    """Fake SentenceTransformer: maps a marker substring in the (prefixed) input to a scalar embedding."""

    def __init__(self, embedding_map, dim=1):
        self.embedding_map = embedding_map
        self.dim = dim
        self.calls: list[str] = []

    def get_sentence_embedding_dimension(self):
        return self.dim

    def encode(self, text):
        self.calls.append(text)
        for marker, value in self.embedding_map.items():
            if marker in text:
                return np.array([value] * self.dim)
        return np.array([0.0] * self.dim)


def _patch_sentence_transformer(monkeypatch, fake_model):
    import sentence_transformers

    monkeypatch.setattr(sentence_transformers, "SentenceTransformer", lambda *_a, **_k: fake_model)


@pytest.mark.asyncio
async def test_high_confidence_direct_result(tmp_path, monkeypatch):
    from app.classifier.embedding_classifier import EmbeddingClassifier

    weights_path = tmp_path / "weights.json"
    _write_weights(weights_path)  # coef=[1.0], intercept=0.0 -> p = sigmoid(embedding)
    fake_model = FakeModel({"HIGH": 5.0})  # sigmoid(5) ~= 0.9933 >= 0.9 (high conf)
    _patch_sentence_transformer(monkeypatch, fake_model)

    classifier = EmbeddingClassifier(weights_path=weights_path)
    result = await classifier.classify("HIGH 幫我查一下天氣")

    assert result.tool_call is True
    assert fake_model.calls[0].startswith("query: ")


@pytest.mark.asyncio
async def test_low_confidence_fallback_to_keyword_match(tmp_path, monkeypatch):
    from app.classifier.embedding_classifier import EmbeddingClassifier

    weights_path = tmp_path / "weights.json"
    _write_weights(weights_path)
    # sigmoid(0) = 0.5 -> mid-confidence band (0.1 < p < 0.9)
    fake_model = FakeModel({"MID": 0.0})
    _patch_sentence_transformer(monkeypatch, fake_model)

    classifier = EmbeddingClassifier(weights_path=weights_path)

    # Mid-confidence + keyword present -> fallback overrides to True
    result_with_keyword = await classifier.classify("MID 查一下匯率")
    assert result_with_keyword.tool_call is True

    # Mid-confidence, p < 0.5, no keyword -> falls through to p >= 0.5 (False)
    fake_model.embedding_map["NOKEYLOW"] = -0.5  # sigmoid(-0.5) ~= 0.378, still mid-band
    result_no_keyword = await classifier.classify("NOKEYLOW 哈囉")
    assert result_no_keyword.tool_call is False


@pytest.mark.asyncio
async def test_configurable_confidence_thresholds(tmp_path, monkeypatch):
    from app.classifier.embedding_classifier import EmbeddingClassifier

    weights_path = tmp_path / "weights.json"
    _write_weights(weights_path)
    # sigmoid(-2.944) ~= 0.05
    fake_model = FakeModel({"CUSTOM": -2.944})
    _patch_sentence_transformer(monkeypatch, fake_model)

    # Default thresholds: p=0.05 <= 0.1 -> direct low-confidence result (False)
    classifier_default = EmbeddingClassifier(weights_path=weights_path)
    result_default = await classifier_default.classify("CUSTOM 查一下匯率")
    assert result_default.tool_call is False

    # Custom low threshold (0.01): p=0.05 no longer <= low_conf -> mid-band,
    # keyword present -> fallback overrides to True
    monkeypatch.setenv("CLASSIFIER_LOW_CONF", "0.01")
    classifier_custom = EmbeddingClassifier(weights_path=weights_path)
    result_custom = await classifier_custom.classify("CUSTOM 查一下匯率")
    assert result_custom.tool_call is True


@pytest.mark.asyncio
async def test_model_load_failure_safe_fallback(tmp_path, monkeypatch, caplog):
    from app.classifier.embedding_classifier import EmbeddingClassifier

    weights_path = tmp_path / "weights.json"
    _write_weights(weights_path)

    import sentence_transformers

    def _raise(*_a, **_k):
        raise ImportError("simulated missing dependency")

    monkeypatch.setattr(sentence_transformers, "SentenceTransformer", _raise)

    classifier = EmbeddingClassifier(weights_path=weights_path)
    with caplog.at_level(logging.WARNING):
        result = await classifier.classify("幫我查一下天氣")

    assert result.tool_call is True
    assert any(rec.levelname == "WARNING" for rec in caplog.records)


@pytest.mark.asyncio
async def test_missing_weights_file_safe_fallback(tmp_path, caplog):
    from app.classifier.embedding_classifier import EmbeddingClassifier

    classifier = EmbeddingClassifier(weights_path=tmp_path / "does_not_exist.json")
    with caplog.at_level(logging.WARNING):
        result = await classifier.classify("幫我查一下天氣")

    assert result.tool_call is True
    assert any(rec.levelname == "WARNING" for rec in caplog.records)


def test_model_is_none_after_init(tmp_path):
    from app.classifier.embedding_classifier import EmbeddingClassifier

    classifier = EmbeddingClassifier(weights_path=tmp_path / "weights.json")
    assert classifier._model is None


@pytest.mark.asyncio
async def test_warmup_does_not_block_event_loop(tmp_path):
    from app.classifier.embedding_classifier import EmbeddingClassifier

    classifier = EmbeddingClassifier(weights_path=tmp_path / "weights.json")

    def slow_load(self):
        time.sleep(0.3)
        self._model = FakeModel({})
        self._coef = np.array([1.0])
        self._intercept = 0.0

    classifier._load_sync = slow_load.__get__(classifier)

    other_task_ran = False

    async def other_coroutine():
        nonlocal other_task_ran
        await asyncio.sleep(0.05)
        other_task_ran = True

    warmup_task = asyncio.create_task(classifier.warmup())
    await asyncio.wait_for(other_coroutine(), timeout=1.0)

    assert other_task_ran is True  # event loop remained responsive during blocking load
    await warmup_task
    assert classifier._model is not None
