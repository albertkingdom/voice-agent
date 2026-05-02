import logging
from collections.abc import Awaitable, Callable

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


# Silence chunks needed after speech to fire on_speech_end (10 × 100ms = 1s)
_SILENCE_END_CHUNKS = 10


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
        self.on_speech_end: Callable[[], Awaitable[None]] | None = None
        self._in_speech: bool = False
        self._silence_count: int = 0

    def reset(self) -> None:
        self._model.reset_states()
        self._in_speech = False
        self._silence_count = 0

    def process_chunk(self, pcm16_bytes: bytes) -> bool:
        """Return True if speech detected in this chunk.

        Silero VAD requires exactly 512 samples per call at 16 kHz.
        Split the incoming chunk and return True if any sub-chunk exceeds threshold.
        """
        audio = np.frombuffer(pcm16_bytes, dtype=np.int16).astype(np.float32) / 32768.0
        window = 512 if self._sample_rate == 16000 else 256
        for i in range(0, len(audio) - window + 1, window):
            tensor = torch.from_numpy(audio[i : i + window])
            if self._model(tensor, self._sample_rate).item() >= self._threshold:
                return True
        return False

    async def feed(self, pcm16_bytes: bytes) -> None:
        """Feed audio and trigger on_speech_start / on_speech_end callbacks."""
        is_speech = self.process_chunk(pcm16_bytes)

        if is_speech:
            self._silence_count = 0
            if not self._in_speech:
                self._in_speech = True
                if self.on_speech_start:
                    await self.on_speech_start()
        else:
            if self._in_speech:
                self._silence_count += 1
                if self._silence_count >= _SILENCE_END_CHUNKS:
                    self._in_speech = False
                    self._silence_count = 0
                    if self.on_speech_end:
                        await self.on_speech_end()
