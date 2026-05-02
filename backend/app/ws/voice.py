import asyncio
import contextlib
import json
import logging

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.audio.utils import b64_decode, b64_encode
from app.providers.base import Capability
from app.providers.registry import registry
from app.router.auto_router import auto_router
from app.router.capabilities import RequiredCapabilities
from app.session.manager import session_manager
from app.vad.silero import SileroVAD

logger = logging.getLogger(__name__)

router = APIRouter()

IDLE_TIMEOUT = 120.0


def _make_barge_in_vad(provider_ref: list) -> SileroVAD:
    vad = SileroVAD()

    async def _on_speech_start() -> None:
        p = provider_ref[0]
        if p:
            await p.on_interrupted()
            await p.interrupt()

    vad.on_speech_start = _on_speech_start
    return vad


@router.websocket("/ws/voice")
async def voice_ws(websocket: WebSocket) -> None:
    await websocket.accept()

    provider = None
    session = None
    vad: SileroVAD | None = None
    idle_task: asyncio.Task | None = None
    # Mutable ref so VAD closure always sees current provider
    provider_ref: list = [None]

    # Pre-routing state (active only when session was started with "auto")
    _is_auto_mode = False
    _routing_vad: SileroVAD | None = None
    _turn_audio_buffer: list[bytes] = []
    _classify_task: asyncio.Task | None = None

    async def send(msg: dict) -> None:
        with contextlib.suppress(Exception):
            await websocket.send_text(json.dumps(msg))

    def reset_idle_timer() -> None:
        nonlocal idle_task
        if idle_task:
            idle_task.cancel()
        idle_task = asyncio.create_task(_idle_timeout())

    async def _idle_timeout() -> None:
        await asyncio.sleep(IDLE_TIMEOUT)
        logger.info("WS idle timeout")
        await websocket.close()

    async def on_audio_chunk(chunk: bytes) -> None:
        await send({"type": "audio_chunk", "data": b64_encode(chunk)})

    async def on_turn_end(text: str = "", user_text: str = "") -> None:
        await send({"type": "turn_end"})
        if session:
            # History pollution guard (known-issues.md Issue #4): if an echo
            # cascade produces empty or pathologically short/long replies,
            # skip recording the turn so the next prompt isn't poisoned.
            stripped = text.strip()
            if 2 <= len(stripped) <= 4000:
                # Issue #6b / Task 14.5: prefer real user transcript when the
                # provider supplies one (OpenAI Realtime via whisper-1).
                # Falls back to "[語音]" placeholder for providers without
                # built-in user-side transcription (e.g. GLM-4-Voice).
                user_content = user_text.strip() or "[語音]"
                session.add_turn("user", user_content)
                session.add_turn("assistant", text)
            else:
                logger.warning(
                    "Skipping assistant turn write (suspect text len=%d)", len(stripped)
                )

    async def on_interrupted() -> None:
        await send({"type": "interrupt"})

    async def on_error(exc: Exception) -> None:
        await send({"type": "error", "message": str(exc)})

    async def _start_provider(
        provider_id: str,
        history: list[dict],
        tools: list[dict] | None = None,
    ) -> None:
        nonlocal provider, session, vad
        config = registry.build_session_config(
            session_id=session.session_id,
            provider_id=provider_id,
            history=history,
            get_history=lambda: session.history_dicts() if session else [],
        )
        if tools:
            config.tools = tools
        p = registry.get_provider(provider_id)
        p.on_audio_chunk = on_audio_chunk
        p.on_turn_end = on_turn_end
        p.on_interrupted = on_interrupted
        p.on_error = on_error
        provider = p
        provider_ref[0] = p

        vad = _make_barge_in_vad(provider_ref) if (config.base_url and not p.handles_own_vad) else None

        await p.connect(config)

    async def _classify_and_maybe_switch(audio_snapshot: bytes) -> None:
        """Run ASR → classifier → potentially switch provider. Non-blocking (called via create_task)."""
        nonlocal provider, session, vad, _routing_vad, _turn_audio_buffer

        from app.asr import transcribe
        from app.classifier import classify
        from app.tools.definitions import TOOLS

        try:
            transcript = await transcribe(audio_snapshot)
            logger.debug("Pre-routing transcript: %r", transcript)
            required = await classify(transcript)
        except Exception:
            logger.exception("Pre-routing classify error — falling back to tool_call=True")
            required = RequiredCapabilities(tool_call=True)

        if not required.tool_call:
            return

        # Current provider already supports tool_call — nothing to do
        if provider and Capability.TOOL_CALL in provider.capabilities:
            return

        # Need a provider that supports tool_call
        capable_id, reason = await auto_router.resolve(required=required)
        if capable_id == "error":
            logger.warning("Smart router: no capable provider (%s)", reason)
            await send({"type": "model_info", "model": "error", "reason": reason})
            return

        if provider and session and capable_id != session.provider_id:
            logger.info("Smart router: switching %s → %s (%s)", session.provider_id, capable_id, reason)
            old_history = session.history_dicts()
            buffered_audio = bytes(audio_snapshot)  # use the snapshot already captured

            await provider.disconnect()
            session_manager.remove(session.session_id)

            session = session_manager.create(capable_id)
            for turn in old_history:
                session.add_turn(turn["role"], turn["content"])

            await _start_provider(capable_id, session.history_dicts(), tools=TOOLS)
            await send({
                "type": "model_info",
                "model": capable_id,
                "reason": f"smart-router: {reason}",
            })

            # Replay buffered audio to the new provider
            if buffered_audio:
                chunk_size = 3200  # 100ms at 16kHz PCM16
                for i in range(0, len(buffered_audio), chunk_size):
                    await provider.send_audio(buffered_audio[i : i + chunk_size])

    def _make_routing_vad(
        audio_buffer: list[bytes],
        classify_task_ref: list,
    ) -> SileroVAD:
        """Create a SileroVAD that buffers audio and triggers ASR+classify on EOS."""
        rvad = SileroVAD()

        async def _on_eos() -> None:
            snapshot = b"".join(audio_buffer)
            audio_buffer.clear()
            # Non-blocking: audio reception continues while this runs (Task 7.4)
            t = asyncio.create_task(_classify_and_maybe_switch(snapshot))
            classify_task_ref[0] = t

        rvad.on_speech_end = _on_eos
        return rvad

    try:
        reset_idle_timer()
        classify_task_ref: list = [None]

        async for raw in websocket.iter_text():
            reset_idle_timer()
            msg = json.loads(raw)
            mtype = msg.get("type")

            if mtype == "audio_chunk":
                if provider is None:
                    continue
                chunk = b64_decode(msg["data"])
                await provider.send_audio(chunk)
                if vad:
                    await vad.feed(chunk)
                # Pre-routing: buffer audio and run EOS VAD
                if _is_auto_mode and _routing_vad:
                    _turn_audio_buffer.append(chunk)
                    await _routing_vad.feed(chunk)

            elif mtype == "end_stream":
                # Mic closed by user — disconnect provider cleanly
                if provider:
                    await provider.disconnect()
                    provider = None
                    provider_ref[0] = None
                if session:
                    session_manager.remove(session.session_id)
                    session = None
                vad = None
                _routing_vad = None
                _is_auto_mode = False
                _turn_audio_buffer.clear()

            elif mtype == "barge_in":
                if provider:
                    await provider.interrupt()

            elif mtype == "start_session":
                if provider:
                    await provider.disconnect()
                    if session:
                        session_manager.remove(session.session_id)

                provider_id: str = msg.get("model", "auto")
                _is_auto_mode = provider_id == "auto"

                if _is_auto_mode:
                    provider_id, reason = await auto_router.resolve()
                    if provider_id == "error":
                        await send({"type": "error", "message": reason})
                        continue
                    await send({"type": "model_info", "model": provider_id, "reason": reason})

                session = session_manager.create(provider_id)
                await _start_provider(provider_id, session.history_dicts())

                if _is_auto_mode:
                    _turn_audio_buffer.clear()
                    _routing_vad = _make_routing_vad(_turn_audio_buffer, classify_task_ref)
                else:
                    _routing_vad = None

                await send({"type": "session_started", "session_id": session.session_id, "model": provider_id})

            elif mtype == "switch_model":
                new_model: str = msg.get("model", "")
                old_history = session.history_dicts() if session else []

                # Resolve "auto" to a concrete provider before instantiating —
                # registry.get_provider("auto") would raise ValueError.
                if new_model == "auto":
                    new_model, reason = await auto_router.resolve()
                    if new_model == "error":
                        await send({"type": "error", "message": reason})
                        continue
                    await send({"type": "model_info", "model": new_model, "reason": reason})

                if provider:
                    await provider.disconnect()
                    if session:
                        session_manager.remove(session.session_id)

                session = session_manager.create(new_model)
                for turn in old_history:
                    session.add_turn(turn["role"], turn["content"])

                await _start_provider(new_model, session.history_dicts())
                await send({"type": "session_started", "session_id": session.session_id, "model": new_model})

            elif mtype == "audio_end_ms":
                from app.providers.openai_realtime import OpenAIRealtimeProvider
                if isinstance(provider, OpenAIRealtimeProvider) and provider._current_item_id:
                    await provider.truncate(provider._current_item_id, msg.get("ms", 0))

    except WebSocketDisconnect:
        logger.info("WS disconnected")
    except Exception as e:
        logger.exception("WS error: %s", e)
    finally:
        if idle_task:
            idle_task.cancel()
        if classify_task_ref[0]:
            classify_task_ref[0].cancel()
        if provider:
            await provider.disconnect()
        if session:
            session_manager.remove(session.session_id)
