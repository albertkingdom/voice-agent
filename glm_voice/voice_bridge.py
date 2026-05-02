"""
voice_bridge.py — GLM-4-Voice inference server

POST /v1/voice/chat
  Request:  { audio_b64, history, temperature, max_new_tokens }
  Response: SSE stream
    data: {"type": "audio_chunk", "audio_b64": "<22050 Hz WAV block>"}
    ...
    data: {"type": "done", "text": "<full text response>"}

GET /health → {"status": "ok"}
"""

import asyncio
import base64
import io
import json
import logging
import os
import sys
import tempfile
import threading
from queue import Queue

import numpy as np
import soundfile as sf
import torch
from fastapi import FastAPI, Request
from fastapi.responses import StreamingResponse
from huggingface_hub import snapshot_download
from pydantic import BaseModel
from transformers import AutoModel, AutoTokenizer, BitsAndBytesConfig, WhisperFeatureExtractor

# GLM-4-Voice repo modules live here
sys.path.insert(0, "/app/glm4voice")
from speech_tokenizer.modeling_whisper import WhisperVQEncoder  # noqa: E402
from speech_tokenizer.utils import extract_speech_token  # noqa: E402
from flow_inference import AudioDecoder  # noqa: E402

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI()

# Global model handles — loaded once at startup
_whisper_model: WhisperVQEncoder | None = None
_feature_extractor: WhisperFeatureExtractor | None = None
_glm_tokenizer: AutoTokenizer | None = None
_glm_model: AutoModel | None = None
_audio_decoder: AudioDecoder | None = None
_audio_token_start: int = 0

# Optional reference audio for consistent voice timbre (Fix #3)
# Set GLM_VOICE_REF_AUDIO to a 5-10s clean WAV path to enable.
_ref_prompt_token: torch.Tensor | None = None
_ref_prompt_feat: torch.Tensor | None = None

BLOCK_SIZE_LIST = [50, 100, 150, 150, 150]


# ── Startup ─────────────────────────────────────────────────────────────────


@app.on_event("startup")
async def load_models() -> None:
    global _whisper_model, _feature_extractor, _glm_tokenizer, _glm_model
    global _audio_decoder, _audio_token_start

    logger.info("Loading WhisperVQ speech tokenizer ...")
    tok_path = snapshot_download("THUDM/glm-4-voice-tokenizer")
    _whisper_model = WhisperVQEncoder.from_pretrained(tok_path).eval().cuda()
    _feature_extractor = WhisperFeatureExtractor.from_pretrained(tok_path)

    logger.info("Loading GLM-4-Voice-9B (NF4 int4) ...")
    bnb = BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_compute_dtype=torch.float16,
    )
    _glm_tokenizer = AutoTokenizer.from_pretrained(
        "THUDM/glm-4-voice-9b", trust_remote_code=True
    )
    _glm_model = AutoModel.from_pretrained(
        "THUDM/glm-4-voice-9b",
        quantization_config=bnb,
        trust_remote_code=True,
        device_map="auto",
    ).eval()
    _audio_token_start = _glm_tokenizer.convert_tokens_to_ids("<|audio_0|>")

    logger.info("Loading audio decoder (flow + hift) ...")
    dec_path = snapshot_download("THUDM/glm-4-voice-decoder")
    _audio_decoder = AudioDecoder(
        config_path=os.path.join(dec_path, "config.yaml"),
        flow_ckpt_path=os.path.join(dec_path, "flow.pt"),
        hift_ckpt_path=os.path.join(dec_path, "hift.pt"),
        device="cuda",
    )
    logger.info("All models ready.")

    ref_audio_path = os.getenv("GLM_VOICE_REF_AUDIO", "")
    if ref_audio_path and os.path.exists(ref_audio_path):
        _load_reference_audio(ref_audio_path)
    elif ref_audio_path:
        logger.warning("GLM_VOICE_REF_AUDIO=%s not found — using random voice", ref_audio_path)

    _warmup_decoder()


def _warmup_decoder() -> None:
    """Run a dummy token2wav so CUDA kernels / flow / HiFT internal state are
    initialized. Without this, the first real request hits a cold-start path
    that occasionally produces noise bursts (known-issues.md Issue #1).
    """
    try:
        dummy_tokens = torch.zeros(1, 50, dtype=torch.long).cuda()
        kwargs: dict = {"uuid": "warmup", "finalize": True}
        if _ref_prompt_token is not None:
            kwargs["prompt_token"] = _ref_prompt_token
        if _ref_prompt_feat is not None:
            kwargs["prompt_feat"] = _ref_prompt_feat
        torch.manual_seed(0)
        _audio_decoder.token2wav(dummy_tokens, **kwargs)
        logger.info("AudioDecoder warmed up.")
    except Exception as exc:
        logger.warning("AudioDecoder warmup skipped: %s", exc)


# ── Schemas ──────────────────────────────────────────────────────────────────


class ChatRequest(BaseModel):
    audio_b64: str
    history: list[dict] = []
    temperature: float = 0.2
    max_new_tokens: int = 2000


# ── Reference audio loader (Fix #3: consistent voice timbre) ─────────────────


def _load_reference_audio(path: str) -> None:
    global _ref_prompt_token, _ref_prompt_feat
    try:
        import torchaudio

        ref_tokens = extract_speech_token(_whisper_model, _feature_extractor, [path])
        _ref_prompt_token = (
            torch.tensor(ref_tokens[0], dtype=torch.int32).unsqueeze(0).cuda()
        )
        waveform, sr = torchaudio.load(path)
        if sr != 22050:
            waveform = torchaudio.functional.resample(waveform, sr, 22050)
        waveform = waveform.mean(0, keepdim=True).cuda()
        _ref_prompt_feat = _audio_decoder.flow.get_mel(waveform)
        logger.info(
            "Reference audio loaded: prompt_token=%s prompt_feat=%s",
            _ref_prompt_token.shape,
            _ref_prompt_feat.shape,
        )
    except Exception as exc:
        _ref_prompt_token = None
        _ref_prompt_feat = None
        logger.warning("Failed to load reference audio: %s — using random voice", exc)


class _GenerationCancelled(Exception):
    pass


# ── Token streamer ────────────────────────────────────────────────────────────


class _AudioTokenStreamer:
    """
    Drop-in BaseStreamer-compatible class.

    Generation thread calls put()/end(); a dedicated decoder thread processes
    audio token blocks so that model.generate() is never blocked by token2wav().
    """

    def __init__(
        self,
        tokenizer: AutoTokenizer,
        audio_decoder: AudioDecoder,
        audio_token_start: int,
        run_id: str,
        loop: asyncio.AbstractEventLoop,
        result_queue: asyncio.Queue,
        prompt_token: torch.Tensor | None = None,
        prompt_feat: torch.Tensor | None = None,
        cancel_event: threading.Event | None = None,
    ) -> None:
        self._tokenizer = tokenizer
        self._audio_decoder = audio_decoder
        self._audio_token_start = audio_token_start
        self._run_id = run_id
        self._loop = loop
        self._q = result_queue
        self._prompt_token = prompt_token
        self._prompt_feat = prompt_feat
        self._cancel_event = cancel_event or threading.Event()
        self._noise_detected = False

        self._skip_prompt = True
        self._audio_buf: list[int] = []
        self._text_toks: list[int] = []
        self._block_idx = 0

        # Decode jobs: (tokens: list[int], finalize: bool) | None (sentinel)
        self._decode_q: Queue = Queue()
        self._decode_done = threading.Event()
        threading.Thread(target=self._decoder_worker, daemon=True).start()

    # ── Decoder worker (separate thread) ─────────────────────────────────────

    def _decoder_worker(self) -> None:
        try:
            while True:
                if self._cancel_event.is_set():
                    logger.info("decoder_worker exit: cancel before get (uuid=%s)", self._run_id)
                    break
                item = self._decode_q.get()
                if item is None:
                    logger.info("decoder_worker exit: sentinel received (uuid=%s)", self._run_id)
                    break
                if self._cancel_event.is_set():
                    logger.info("decoder_worker exit: cancel after get (uuid=%s)", self._run_id)
                    break
                tokens, finalize = item
                wav_bytes = self._decode(tokens, finalize)
                if finalize:
                    logger.info(
                        "decoder_worker: finalize block decoded (uuid=%s, wav=%s)",
                        self._run_id, "yes" if wav_bytes else "DROPPED",
                    )
                if self._noise_detected:
                    # Decoder state is corrupted; abort to prevent cascading noise.
                    logger.warning("Aborting generation due to noise burst (uuid=%s)", self._run_id)
                    self._cancel_event.set()
                    self._push({"type": "done", "text": ""})
                    self._push(None)
                    return
                if wav_bytes:
                    self._push({
                        "type": "audio_chunk",
                        "audio_b64": base64.b64encode(wav_bytes).decode(),
                    })
        except Exception as exc:
            logger.exception("Decoder worker crashed: %s", exc)
        finally:
            self._decode_done.set()

    # ── BaseStreamer interface (called from generation thread) ────────────────

    def put(self, value: torch.Tensor) -> None:
        if self._cancel_event.is_set():
            raise _GenerationCancelled()
        if self._skip_prompt:
            self._skip_prompt = False
            return  # discard prompt echo

        for tok_id in value.view(-1).tolist():
            if tok_id >= self._audio_token_start:
                self._audio_buf.append(tok_id - self._audio_token_start)
            else:
                self._text_toks.append(tok_id)

            target = BLOCK_SIZE_LIST[min(self._block_idx, len(BLOCK_SIZE_LIST) - 1)]
            if len(self._audio_buf) >= target:
                block = self._audio_buf[:target]
                del self._audio_buf[:target]
                self._decode_q.put((block, False))
                self._block_idx += 1

    def end(self) -> None:
        # Flush remaining audio tokens and signal decoder to stop
        leftover = len(self._audio_buf)
        self._decode_q.put((list(self._audio_buf), True))
        self._decode_q.put(None)  # sentinel
        finished = self._decode_done.wait(timeout=60.0)

        text = (
            self._tokenizer.decode(self._text_toks, skip_special_tokens=True)
            if self._text_toks
            else ""
        )
        # Issue #7 diagnostic: leftover = audio tokens flushed in finalize block
        # text_toks vs audio_blocks → tells us if model emitted balanced
        # audio/text or stopped audio early.
        logger.info(
            "streamer.end: text_toks=%d audio_blocks=%d finalize_leftover=%d "
            "decode_done=%s noise=%s",
            len(self._text_toks), self._block_idx, leftover, finished, self._noise_detected,
        )

        if self._noise_detected:
            return  # decoder worker already pushed done + None

        self._push({"type": "done", "text": text})
        self._push(None)  # sentinel → tells SSE consumer to stop

    def _decode(self, tokens: list[int], finalize: bool) -> bytes | None:
        tts = (
            torch.tensor(tokens, dtype=torch.long).unsqueeze(0).cuda()
            if tokens
            else torch.zeros(1, 0, dtype=torch.long).cuda()
        )
        kwargs: dict = {"uuid": self._run_id, "finalize": finalize}
        if self._prompt_token is not None:
            kwargs["prompt_token"] = self._prompt_token
        if self._prompt_feat is not None:
            kwargs["prompt_feat"] = self._prompt_feat
        try:
            # Fix flow-matching noise seed so each block converges deterministically.
            # Combined with reference audio + warmup, this eliminates the
            # cold-start noise burst (known-issues.md Issue #1, option 1+2).
            torch.manual_seed(42 + self._block_idx)
            wav, _ = self._audio_decoder.token2wav(tts, **kwargs)
            audio = wav.squeeze().float().cpu().numpy()
            if audio.size == 0:
                return None
            peak = float(np.max(np.abs(audio)))
            rms = float(np.sqrt(np.mean(audio * audio)))
            logger.info(
                "decode block=%d tokens=%d finalize=%s peak=%.3f rms=%.3f",
                self._block_idx, len(tokens), finalize, peak, rms,
            )
            # Bad block detection: HiFT decoder occasionally outputs garbage
            # (especially the first cold-start block). Symptoms: peak clipped
            # at ~1.0 plus RMS far above normal speech (~0.03–0.05).
            # Old `peak > 1.5` guard never fired because clipping caps at 1.0.
            # Skip this block and continue generation rather than aborting.
            if peak >= 0.99 and rms > 0.15:
                logger.warning(
                    "AudioDecoder: bad block dropped (peak=%.2f rms=%.2f, block_idx=%d)",
                    peak, rms, self._block_idx,
                )
                return None
            buf = io.BytesIO()
            sf.write(buf, audio, 22050, format="WAV", subtype="PCM_16")
            return buf.getvalue()
        except Exception as exc:
            logger.warning("AudioDecoder error: %s", exc)
            return None

    def _push(self, item: dict | None) -> None:
        self._loop.call_soon_threadsafe(self._q.put_nowait, item)


# ── Helpers ───────────────────────────────────────────────────────────────────


def _sse(data: dict) -> str:
    return f"data: {json.dumps(data, ensure_ascii=False)}\n\n"


def _build_prompt(speech_token_str: str, history: list[dict]) -> str:
    parts: list[str] = []
    for turn in history:
        role = turn.get("role", "user")
        content = turn.get("content", "")
        if content:
            parts.append(f"<|{role}|>\n{content}\n")
    parts.append(
        f"<|user|>\n{speech_token_str}<|end_of_audio|>\n"
        f"<|assistant|>streaming_transcription\n"
    )
    return "".join(parts)


# ── Main endpoint ─────────────────────────────────────────────────────────────


async def _stream_response(request: Request, req: ChatRequest):
    import uuid as _uuid

    run_id = str(_uuid.uuid4())
    cancel_event = threading.Event()
    audio_bytes = base64.b64decode(req.audio_b64)

    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
        f.write(audio_bytes)
        tmp_path = f.name

    try:
        loop = asyncio.get_event_loop()

        # Extract speech tokens (runs on GPU — offload to thread to avoid blocking loop)
        # utts must be a list; passing a bare string iterates over characters
        all_speech_tokens = await loop.run_in_executor(
            None,
            lambda: extract_speech_token(_whisper_model, _feature_extractor, [tmp_path]),
        )
        speech_token_str = "".join(f"<|audio_{x}|>" for x in all_speech_tokens[0])

        prompt = _build_prompt(speech_token_str, req.history)
        model_device = next(_glm_model.parameters()).device
        inputs = _glm_tokenizer([prompt], return_tensors="pt").to(model_device)

        result_queue: asyncio.Queue = asyncio.Queue()
        streamer = _AudioTokenStreamer(
            tokenizer=_glm_tokenizer,
            audio_decoder=_audio_decoder,
            audio_token_start=_audio_token_start,
            run_id=run_id,
            loop=loop,
            result_queue=result_queue,
            prompt_token=_ref_prompt_token,
            prompt_feat=_ref_prompt_feat,
            cancel_event=cancel_event,
        )

        def _gen_thread() -> None:
            try:
                with torch.no_grad():
                    _glm_model.generate(
                        **inputs,
                        max_new_tokens=req.max_new_tokens,
                        temperature=req.temperature,
                        do_sample=req.temperature > 0.0,
                        streamer=streamer,
                    )
            except _GenerationCancelled:
                logger.info("GLM generation cancelled (run_id=%s)", run_id)
            except Exception as exc:
                logger.exception("GLM generate error: %s", exc)
                loop.call_soon_threadsafe(result_queue.put_nowait, {"type": "error", "message": str(exc)})
                loop.call_soon_threadsafe(result_queue.put_nowait, None)

        threading.Thread(target=_gen_thread, daemon=True).start()

        while True:
            if await request.is_disconnected():
                logger.info("Client disconnected, cancelling generation (run_id=%s)", run_id)
                cancel_event.set()
                break
            try:
                item = await asyncio.wait_for(result_queue.get(), timeout=1.0)
            except asyncio.TimeoutError:
                continue
            if item is None:
                break
            yield _sse(item)

    except GeneratorExit:
        cancel_event.set()
    except Exception as exc:
        logger.exception("voice_bridge error: %s", exc)
        yield _sse({"type": "error", "message": str(exc)})
    finally:
        cancel_event.set()
        os.unlink(tmp_path)


@app.post("/v1/voice/chat")
async def voice_chat(request: Request, req: ChatRequest) -> StreamingResponse:
    return StreamingResponse(
        _stream_response(request, req),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/health")
async def health() -> dict:
    return {"status": "ok"}
