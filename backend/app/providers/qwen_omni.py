import asyncio
import base64
import logging

import httpx

from app.audio.utils import pcm16_to_wav_bytes
from app.providers.base import VoiceProvider, SessionConfig
from app.vad.silero import SileroVAD

logger = logging.getLogger(__name__)

# Required by vllm-omni for Qwen Omni audio output to activate
QWEN_SYSTEM_PROMPT = (
    "You are Qwen, a virtual human developed by the Qwen Team, Alibaba Group, "
    "capable of perceiving auditory and visual inputs, as well as generating text and speech."
)

# VAD debounce: consecutive chunks needed to confirm speech start / end
SPEECH_START_CHUNKS = 2   # 2 × 100ms = 200ms of speech to enter speaking state
SILENCE_END_CHUNKS = 8    # 8 × 100ms = 800ms of silence to trigger request

# Skip requests shorter than this (avoids sending silence / noise)
MIN_AUDIO_BYTES = 16000 * 2 * 0  # 0 s minimum — let VAD do the filtering

# Playback chunk size sent to frontend: ~100ms at 24 kHz PCM16
PLAYBACK_CHUNK_SIZE = 4800


class QwenOmniProvider(VoiceProvider):
    """
    Provider for Qwen2.5-Omni / Qwen3-Omni via vllm-omni.

    Turn-based flow:
      1. User audio arrives via send_audio(); Silero VAD detects end-of-speech
      2. Accumulated PCM is packed into WAV and POSTed to /v1/chat/completions
      3. Response audio (base64 WAV) is decoded and streamed to frontend in chunks
      4. on_turn_end() is called to signal the frontend to resume listening

    Audio streaming from vllm-omni is not supported (framework limitation as of
    vllm-omni v0.18); the response is always a complete base64-encoded audio blob.
    Barge-in is therefore not applicable — handled by handles_own_vad=True.
    """

    handles_own_vad = True  # tells voice.py not to create the barge-in VAD

    def __init__(self) -> None:
        self._config: SessionConfig | None = None
        self._buffer: list[bytes] = []
        self._vad = SileroVAD(threshold=0.5)
        self._speech_count = 0
        self._silence_count = 0
        self._is_speaking = False
        self._request_task: asyncio.Task | None = None
        self._cancelled = False

    # ------------------------------------------------------------------
    # VoiceProvider interface
    # ------------------------------------------------------------------

    async def connect(self, session_config: SessionConfig) -> None:
        self._config = session_config
        self._buffer.clear()
        self._speech_count = 0
        self._silence_count = 0
        self._is_speaking = False
        self._cancelled = False
        self._vad.reset()

    async def send_audio(self, chunk: bytes) -> None:
        self._buffer.append(chunk)
        is_speech = self._vad.process_chunk(chunk)

        if is_speech:
            self._speech_count += 1
            self._silence_count = 0
            if self._speech_count >= SPEECH_START_CHUNKS:
                self._is_speaking = True
        else:
            if self._is_speaking:
                self._silence_count += 1
                if self._silence_count >= SILENCE_END_CHUNKS:
                    self._is_speaking = False
                    self._speech_count = 0
                    self._silence_count = 0
                    await self._trigger_request()

    async def interrupt(self) -> None:
        self._buffer.clear()
        self._is_speaking = False
        self._speech_count = 0
        self._silence_count = 0
        self._cancelled = True
        if self._request_task and not self._request_task.done():
            self._request_task.cancel()

    async def disconnect(self) -> None:
        await self.interrupt()
        self._vad.reset()
        self._config = None

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    async def _trigger_request(self) -> None:
        if self._request_task and not self._request_task.done():
            # Previous request still in flight; drop this utterance
            logger.warning("QwenOmni: dropping utterance, previous request still running")
            self._buffer.clear()
            return

        audio = b"".join(self._buffer)
        self._buffer.clear()

        if len(audio) <= MIN_AUDIO_BYTES:
            return

        self._cancelled = False
        self._request_task = asyncio.create_task(self._call_qwen(audio))

    async def _call_qwen(self, audio_data: bytes) -> None:
        assert self._config is not None
        wav_b64 = base64.b64encode(pcm16_to_wav_bytes(audio_data)).decode()
        base_url = self._config.base_url.rstrip("/")
        url = f"{base_url}/v1/chat/completions"

        messages: list[dict] = [{"role": "system", "content": QWEN_SYSTEM_PROMPT}]
        for turn in self._config.history:
            content = turn.get("content", "")
            if content:
                messages.append({"role": turn["role"], "content": content})
        messages.append({
            "role": "user",
            "content": [
                {"type": "audio_url", "audio_url": {"url": f"data:audio/wav;base64,{wav_b64}"}}
            ],
        })

        try:
            async with httpx.AsyncClient(timeout=120.0) as client:
                resp = await client.post(url, json={
                    "model": self._config.model,
                    "messages": messages,
                    "modalities": ["audio"],
                })
                resp.raise_for_status()
                data = resp.json()

            audio_b64: str = data["choices"][0]["message"]["audio"]["data"]
            pcm_bytes = base64.b64decode(audio_b64)

            for i in range(0, len(pcm_bytes), PLAYBACK_CHUNK_SIZE):
                if self._cancelled:
                    break
                await self.on_audio_chunk(pcm_bytes[i: i + PLAYBACK_CHUNK_SIZE])

            if not self._cancelled:
                await self.on_turn_end()

        except asyncio.CancelledError:
            pass
        except Exception as exc:
            logger.exception("QwenOmni request failed: %s", exc)
            if hasattr(self, "on_error"):
                await self.on_error(exc)
        finally:
            self._cancelled = False
