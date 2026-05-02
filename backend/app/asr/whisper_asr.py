import io
import logging
import os
import wave

import httpx

logger = logging.getLogger(__name__)

_OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
_WHISPER_URL = "https://api.openai.com/v1/audio/transcriptions"
_TIMEOUT = 10.0


def _pcm16_to_wav_bytes(pcm16: bytes, sample_rate: int = 16000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(pcm16)
    return buf.getvalue()


async def transcribe(audio_pcm16: bytes) -> str:
    """Transcribe PCM16 audio to text via OpenAI Whisper API.

    Returns empty string on failure (never raises).
    """
    if not audio_pcm16:
        return ""
    if not _OPENAI_API_KEY:
        logger.warning("ASR skipped: OPENAI_API_KEY not set")
        return ""
    try:
        wav_bytes = _pcm16_to_wav_bytes(audio_pcm16)
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            resp = await client.post(
                _WHISPER_URL,
                headers={"Authorization": f"Bearer {_OPENAI_API_KEY}"},
                files={"file": ("audio.wav", wav_bytes, "audio/wav")},
                data={"model": "whisper-1"},
            )
            resp.raise_for_status()
            return resp.json().get("text", "")
    except Exception:
        logger.exception("ASR transcription failed")
        return ""
