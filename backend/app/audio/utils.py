import base64

import librosa
import numpy as np


def decode_pcm16(data: bytes) -> np.ndarray:
    """Convert raw PCM16 bytes to float32 numpy array."""
    return np.frombuffer(data, dtype=np.int16).astype(np.float32) / 32768.0


def encode_pcm16(audio: np.ndarray) -> bytes:
    """Convert float32 numpy array to raw PCM16 bytes."""
    return (audio * 32768.0).clip(-32768, 32767).astype(np.int16).tobytes()


def resample(audio: np.ndarray, from_hz: int, to_hz: int) -> np.ndarray:
    """Resample audio from one sample rate to another."""
    if from_hz == to_hz:
        return audio
    return librosa.resample(audio, orig_sr=from_hz, target_sr=to_hz)


def upsample_to_24k(pcm16_bytes: bytes, from_hz: int = 16000) -> bytes:
    """PCM16 bytes at from_hz → PCM16 bytes at 24kHz."""
    audio = decode_pcm16(pcm16_bytes)
    resampled = resample(audio, from_hz, 24000)
    return encode_pcm16(resampled)


def b64_encode(data: bytes) -> str:
    return base64.b64encode(data).decode()


def b64_decode(s: str) -> bytes:
    return base64.b64decode(s)
