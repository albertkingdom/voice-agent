import asyncio
import contextlib
import json
import logging

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.audio.utils import b64_decode, b64_encode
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
    provider_ref: list = [None]

    # "routing" = buffering audio, waiting for first EOS to pick provider
    # "active"  = provider is running normally
    _routing_state: str = "idle"
    _routing_vad: SileroVAD | None = None
    _audio_buffer: list[bytes] = []
    classify_task_ref: list = [None]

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
            stripped = text.strip()
            if 2 <= len(stripped) <= 4000:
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

    async def _route_and_start(audio_snapshot: bytes) -> None:
        """ASR → classify → start the right provider → replay buffered audio."""
        nonlocal provider, session, _routing_state

        from app.asr import transcribe
        from app.classifier import classify
        from app.tools.definitions import TOOLS

        try:
            transcript = await transcribe(audio_snapshot)
            logger.info("Pre-routing transcript: %r", transcript[:80])
            required = await classify(transcript)
            logger.info("Pre-routing classify: tool_call=%s", required.tool_call)
        except Exception:
            logger.exception("Pre-routing error — fallback tool_call=True")
            required = RequiredCapabilities(tool_call=True)

        provider_id, reason = await auto_router.resolve(required=required)
        if provider_id == "error":
            logger.warning("Smart router error: %s", reason)
            await send({"type": "error", "message": reason})
            return

        logger.info("Smart router: starting %s (%s)", provider_id, reason)
        tools = TOOLS if required.tool_call else None

        if session is None:
            # session was cleaned up (e.g. end_stream) before task finished
            return

        # Disconnect placeholder if any (shouldn't be set in routing state, but guard)
        if provider:
            await provider.disconnect()

        old_provider_id = session.provider_id
        if old_provider_id != provider_id:
            # Recreate session under the new provider id
            old_history = session.history_dicts()
            session_manager.remove(session.session_id)
            session = session_manager.create(provider_id)
            for turn in old_history:
                session.add_turn(turn["role"], turn["content"])

        await _start_provider(provider_id, session.history_dicts(), tools=tools)
        await send({"type": "model_info", "model": provider_id, "reason": f"smart-router: {reason}"})
        await send({"type": "session_started", "session_id": session.session_id, "model": provider_id})

        # Replay buffered audio so the provider processes this turn
        chunk_size = 3200  # 100 ms at 16 kHz PCM16
        for i in range(0, len(audio_snapshot), chunk_size):
            await provider.send_audio(audio_snapshot[i : i + chunk_size])

        _routing_state = "active"

    def _make_routing_vad(audio_buffer: list[bytes], task_ref: list) -> SileroVAD:
        rvad = SileroVAD()

        async def _on_eos() -> None:
            snapshot = b"".join(audio_buffer)
            audio_buffer.clear()
            t = asyncio.create_task(_route_and_start(snapshot))
            task_ref[0] = t

        rvad.on_speech_end = _on_eos
        return rvad

    try:
        reset_idle_timer()

        async for raw in websocket.iter_text():
            reset_idle_timer()
            msg = json.loads(raw)
            mtype = msg.get("type")

            if mtype == "audio_chunk":
                chunk = b64_decode(msg["data"])

                if _routing_state == "routing":
                    # Buffer audio; do NOT send to any provider yet
                    _audio_buffer.append(chunk)
                    if _routing_vad:
                        await _routing_vad.feed(chunk)

                elif _routing_state == "active":
                    if provider is None:
                        continue
                    await provider.send_audio(chunk)
                    if vad:
                        await vad.feed(chunk)

                # if "idle" (non-auto session) or provider not yet ready: send directly
                elif provider is not None:
                    await provider.send_audio(chunk)
                    if vad:
                        await vad.feed(chunk)

            elif mtype == "end_stream":
                if provider:
                    await provider.disconnect()
                    provider = None
                    provider_ref[0] = None
                if session:
                    session_manager.remove(session.session_id)
                    session = None
                vad = None
                _routing_vad = None
                _routing_state = "idle"
                _audio_buffer.clear()

            elif mtype == "barge_in":
                if provider:
                    await provider.interrupt()

            elif mtype == "start_session":
                if provider:
                    await provider.disconnect()
                    if session:
                        session_manager.remove(session.session_id)

                provider_id: str = msg.get("model", "auto")

                if provider_id == "auto":
                    # Don't start any provider yet — wait for first EOS to route
                    _routing_state = "routing"
                    _audio_buffer.clear()
                    # Create a placeholder session so history works
                    session = session_manager.create("auto")
                    _routing_vad = _make_routing_vad(_audio_buffer, classify_task_ref)
                    await send({"type": "session_started", "session_id": session.session_id, "model": "auto"})
                else:
                    _routing_state = "idle"
                    _routing_vad = None
                    session = session_manager.create(provider_id)
                    await _start_provider(provider_id, session.history_dicts())
                    await send({"type": "session_started", "session_id": session.session_id, "model": provider_id})

            elif mtype == "switch_model":
                new_model: str = msg.get("model", "")
                old_history = session.history_dicts() if session else []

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

                _routing_state = "idle"
                _routing_vad = None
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
