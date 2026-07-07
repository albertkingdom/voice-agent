import asyncio
import json
import logging
import math
import os
from pathlib import Path

import numpy as np

from app.classifier.rules import has_keyword_match
from app.router.capabilities import RequiredCapabilities

logger = logging.getLogger(__name__)

_DEFAULT_WEIGHTS_PATH = Path(__file__).resolve().parent / "model_weights.json"


class EmbeddingClassifier:
    """Embedding + logistic regression classifier for tool-call routing.

    Model and weights are loaded lazily (on first `classify()`/`warmup()` call,
    not at `__init__`), and loading always runs in a worker thread so it never
    blocks the event loop.
    """

    def __init__(
        self,
        model_name: str = "intfloat/multilingual-e5-small",
        weights_path: Path = _DEFAULT_WEIGHTS_PATH,
    ) -> None:
        self.model_name = model_name
        self.weights_path = weights_path
        self.high_conf = float(os.getenv("CLASSIFIER_HIGH_CONF", "0.9"))
        self.low_conf = float(os.getenv("CLASSIFIER_LOW_CONF", "0.1"))
        self._model = None
        self._coef: np.ndarray | None = None
        self._intercept: float | None = None
        self._lock = asyncio.Lock()

    def _load_sync(self) -> None:
        """Synchronous, CPU/IO-bound model + weights loading. Run via to_thread only."""
        from sentence_transformers import SentenceTransformer

        with self.weights_path.open("r", encoding="utf-8") as f:
            weights = json.load(f)

        embedding_dim = int(weights["embedding_dim"])
        coef = np.array(weights["coef"], dtype=np.float64)
        intercept = float(weights["intercept"])

        model = SentenceTransformer(self.model_name)
        actual_dim = model.get_sentence_embedding_dimension()
        if actual_dim != embedding_dim or coef.shape[0] != embedding_dim:
            raise ValueError(
                f"embedding_dim mismatch: weights={embedding_dim}, "
                f"model={actual_dim}, coef={coef.shape[0]}"
            )

        self._model = model
        self._coef = coef
        self._intercept = intercept

    async def warmup(self) -> None:
        """Background warmup: safe to call from FastAPI startup, never raises."""
        if self._model is not None:
            return
        async with self._lock:
            if self._model is not None:
                return
            try:
                await asyncio.to_thread(self._load_sync)
            except Exception:
                logger.warning("EmbeddingClassifier warmup failed", exc_info=True)

    async def _ensure_loaded(self) -> None:
        if self._model is not None:
            return
        async with self._lock:
            if self._model is not None:
                return
            await asyncio.to_thread(self._load_sync)

    def _encode_and_score(self, transcript: str) -> float:
        embedding = self._model.encode("query: " + transcript)
        z = float(np.dot(embedding, self._coef) + self._intercept)
        return 1.0 / (1.0 + math.exp(-z))

    async def classify(self, transcript: str) -> RequiredCapabilities:
        try:
            await self._ensure_loaded()
            p = await asyncio.to_thread(self._encode_and_score, transcript)
        except Exception:
            logger.warning(
                "EmbeddingClassifier failed, falling back to tool_call=True", exc_info=True
            )
            logger.info(
                "classifier_decision transcript=%r p=None result=True keyword_fallback=safe_fallback",
                transcript,
            )
            return RequiredCapabilities(tool_call=True)

        keyword_match = has_keyword_match(transcript)
        keyword_fallback_triggered = False

        if p >= self.high_conf or p <= self.low_conf:
            result = p >= self.high_conf
        elif keyword_match:
            result = True
            keyword_fallback_triggered = True
        else:
            result = p >= 0.5

        logger.info(
            "classifier_decision transcript=%r p=%.4f result=%s keyword_fallback=%s",
            transcript, p, result, keyword_fallback_triggered,
        )
        return RequiredCapabilities(tool_call=result)
