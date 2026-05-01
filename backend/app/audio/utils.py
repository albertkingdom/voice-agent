import base64
import io

import librosa
import numpy as np
import soundfile as sf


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


def pcm16_to_wav_bytes(pcm16_bytes: bytes, sample_rate: int = 16000) -> bytes:
    """Pack raw PCM16 bytes into an in-memory WAV file and return the bytes."""
    audio = np.frombuffer(pcm16_bytes, dtype=np.int16)
    buf = io.BytesIO()
    sf.write(buf, audio, sample_rate, format="WAV", subtype="PCM_16")
    return buf.getvalue()


def wav_bytes_to_pcm16(wav_bytes: bytes, target_hz: int = 24000) -> bytes:
    """Decode a WAV file (any sample rate) to PCM16 bytes at target_hz."""
    buf = io.BytesIO(wav_bytes)
    audio, sr = sf.read(buf, dtype="float32")
    if audio.ndim > 1:
        audio = audio.mean(axis=1)
    resampled = resample(audio, sr, target_hz)
    return encode_pcm16(resampled)


def b64_encode(data: bytes) -> str:
    return base64.b64encode(data).decode()


def b64_decode(s: str) -> bytes:
    return base64.b64decode(s)
