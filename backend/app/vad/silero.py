import asyncio
import logging
from typing import Awaitable, Callable

import numpy as np
import torch

logger = logging.getLogger(__name__)

_model = None
_utils = None


def _load_model():
    global _model, _utils
    if _model is None:
        _model, _utils = torch.hub.load(
            repo_or_dir="snakers4/silero-vad",
            model="silero_vad",
            force_reload=False,
        )
    return _model, _utils


class SileroVAD:
    """
    Wraps Silero VAD for server-side voice activity detection.
    Used only when a local model provider is active.
    """

    def __init__(self, threshold: float = 0.5, sample_rate: int = 16000) -> None:
        self._threshold = threshold
        self._sample_rate = sample_rate
        self._model, _ = _load_model()
        self._model.reset_states()
        self.on_speech_start: Callable[[], Awaitable[None]] | None = None

    def reset(self) -> None:
        self._model.reset_states()

    def process_chunk(self, pcm16_bytes: bytes) -> bool:
        """Return True if speech detected in this chunk."""
        audio = np.frombuffer(pcm16_bytes, dtype=np.int16).astype(np.float32) / 32768.0
        tensor = torch.from_numpy(audio)
        confidence = self._model(tensor, self._sample_rate).item()
        return confidence >= self._threshold

    async def feed(self, pcm16_bytes: bytes) -> None:
        """Feed audio and trigger on_speech_start callback if speech detected."""
        if self.process_chunk(pcm16_bytes) and self.on_speech_start:
            await self.on_speech_start()
