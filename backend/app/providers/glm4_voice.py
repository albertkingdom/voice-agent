import asyncio
import base64
import json
import logging
import os
import time
import wave

import httpx
import numpy as np

from app.audio.utils import pcm16_to_wav_bytes, wav_bytes_to_pcm16
from app.providers.base import SessionConfig, VoiceProvider
from app.vad.silero import SileroVAD

logger = logging.getLogger(__name__)

# VAD debounce thresholds for end-of-speech detection
SPEECH_START_CHUNKS = 2   # 2 × 100ms = 200ms to enter speaking state
SILENCE_END_CHUNKS = 8    # 8 × 100ms = 800ms of silence to fire request
PRE_ROLL_CHUNKS = 3       # 3 × 100ms = 300ms of audio kept before speech_start

# Debug: set GLM_VOICE_DEBUG_DIR=/path/to/dir to dump per-turn user/assistant WAVs
DEBUG_DIR = os.environ.get("GLM_VOICE_DEBUG_DIR", "").strip() or None


def _peak_rms(pcm16: bytes) -> tuple[float, float]:
    if not pcm16:
        return 0.0, 0.0
    arr = np.frombuffer(pcm16, dtype=np.int16).astype(np.float32) / 32768.0
    return float(np.max(np.abs(arr))), float(np.sqrt(np.mean(arr * arr)))


def _dump_wav(path: str, pcm16: bytes, sr: int) -> None:
    try:
        with wave.open(path, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(sr)
            w.writeframes(pcm16)
    except Exception as e:
        logger.warning("dump wav failed: %s", e)


class GLM4VoiceProvider(VoiceProvider):
    """
    Provider for GLM-4-Voice-9B via the self-hosted voice_bridge SSE server.

    Turn-based flow:
      1. send_audio() accumulates PCM16 chunks; Silero VAD detects end-of-speech
      2. Accumulated PCM is packed into WAV and POSTed to {base_url}/v1/voice/chat
      3. SSE stream yields audio_chunk events (22050 Hz WAV) → resampled to 24kHz PCM16
      4. SSE stream ends with a done event → on_turn_end() is called
    """

    handles_own_vad = True
    capabilities: frozenset[str] = frozenset()

    def __init__(self) -> None:
        self._config: SessionConfig | None = None
        self._buffer: list[bytes] = []
        self._vad = SileroVAD(threshold=0.5)
        self._speech_count = 0
        self._silence_count = 0
        self._is_speaking = False
        self._request_task: asyncio.Task | None = None
        self._cancelled = False

    # ── VoiceProvider interface ───────────────────────────────────────────────

    async def connect(self, session_config: SessionConfig) -> None:
        self._config = session_config
        self._buffer.clear()
        self._speech_count = 0
        self._silence_count = 0
        self._is_speaking = False
        self._cancelled = False
        self._vad.reset()

    async def send_audio(self, chunk: bytes) -> None:
        is_speech = self._vad.process_chunk(chunk)

        # Only buffer once we're (about to be) speaking, plus a small pre-roll
        # of recent chunks so we don't clip the leading phoneme. Without this,
        # ambient silence/noise between turns accumulates and dominates the
        # tokens fed to the model → OOD speech tokens → wrong answers.
        if self._is_speaking or is_speech:
            self._buffer.append(chunk)
        else:
            self._buffer.append(chunk)
            if len(self._buffer) > PRE_ROLL_CHUNKS:
                self._buffer.pop(0)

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

    # ── Internal ──────────────────────────────────────────────────────────────

    async def _trigger_request(self) -> None:
        if self._request_task and not self._request_task.done():
            logger.warning("GLM4Voice: dropping utterance, previous request still running")
            self._buffer.clear()
            return

        audio = b"".join(self._buffer)
        self._buffer.clear()

        if not audio:
            return

        peak, rms = _peak_rms(audio)
        logger.info(
            "GLM4Voice user_utterance: bytes=%d dur=%.2fs peak=%.3f rms=%.3f",
            len(audio), len(audio) / 2 / 16000, peak, rms,
        )
        if DEBUG_DIR:
            ts = int(time.time() * 1000)
            os.makedirs(DEBUG_DIR, exist_ok=True)
            _dump_wav(f"{DEBUG_DIR}/{ts}_user.wav", audio, 16000)
            self._debug_ts = ts
        else:
            self._debug_ts = None

        self._cancelled = False
        self._request_task = asyncio.create_task(self._call_glm(audio))

    async def _call_glm(self, audio_data: bytes) -> None:
        assert self._config is not None
        wav_b64 = base64.b64encode(pcm16_to_wav_bytes(audio_data)).decode()
        base_url = self._config.base_url.rstrip("/")
        url = f"{base_url}/v1/voice/chat"

        payload = {
            "audio_b64": wav_b64,
            "history": self._config.get_history(),
            "temperature": 0.2,
            # Each audio second uses ~12.5 audio tokens. With 500 cap, model
            # ran out of budget and audio got cut off mid-sentence (Issue #7).
            # 2000 allows ~120s of speech, plenty for normal turns.
            "max_new_tokens": 2000,
        }

        chunk_idx = 0
        assistant_pcm = bytearray()
        total_audio_bytes = 0
        try:
            async with (
                httpx.AsyncClient(timeout=120.0) as client,
                client.stream("POST", url, json=payload) as resp,
            ):
                    resp.raise_for_status()
                    async for line in resp.aiter_lines():
                        if self._cancelled:
                            break
                        if not line.startswith("data: "):
                            continue
                        event = json.loads(line[6:])
                        etype = event.get("type")

                        if etype == "audio_chunk":
                            wav_bytes = base64.b64decode(event["audio_b64"])
                            pcm16 = wav_bytes_to_pcm16(wav_bytes, target_hz=24000)
                            peak, rms = _peak_rms(pcm16)
                            flag = " ⚠HIGH" if peak > 0.95 else ""
                            logger.info(
                                "GLM4Voice audio_chunk[%d]: bytes=%d peak=%.3f rms=%.3f%s",
                                chunk_idx, len(pcm16), peak, rms, flag,
                            )
                            chunk_idx += 1
                            total_audio_bytes += len(pcm16)
                            if DEBUG_DIR:
                                assistant_pcm.extend(pcm16)
                            await self.on_audio_chunk(pcm16)

                        elif etype == "done":
                            text = event.get("text", "")
                            audio_secs = total_audio_bytes / 2 / 24000
                            # Issue #7 diagnostic: ~3-4 chars/sec is normal Mandarin
                            # speech rate. Ratio < 2 chars/sec ≈ audio cut off early.
                            ratio = len(text) / audio_secs if audio_secs > 0 else 0
                            cutoff_flag = " ⚠CUTOFF" if ratio > 5 else ""
                            logger.info(
                                "GLM4Voice turn_done: text_len=%d chunks=%d audio=%.1fs ratio=%.1fc/s%s text=%r",
                                len(text), chunk_idx, audio_secs, ratio, cutoff_flag, text[:200],
                            )
                            if DEBUG_DIR and self._debug_ts and assistant_pcm:
                                _dump_wav(
                                    f"{DEBUG_DIR}/{self._debug_ts}_assistant.wav",
                                    bytes(assistant_pcm), 24000,
                                )
                            if not self._cancelled:
                                # Discard audio buffered during response playback.
                                # Without this, ambient noise accumulated while the
                                # model was speaking immediately triggers a new request.
                                self._buffer.clear()
                                self._is_speaking = False
                                self._speech_count = 0
                                self._silence_count = 0
                                self._vad.reset()
                                await self.on_turn_end(event.get("text", ""))
                            break

                        elif etype == "error":
                            raise RuntimeError(event.get("message", "voice_bridge error"))

        except asyncio.CancelledError:
            pass
        except Exception as exc:
            logger.exception("GLM4Voice request failed: %s", exc)
            if hasattr(self, "on_error"):
                await self.on_error(exc)
        finally:
            self._cancelled = False
