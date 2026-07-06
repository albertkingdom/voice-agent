import asyncio
import json
import logging

import websockets

from app.audio.utils import b64_decode, b64_encode, upsample_to_24k
from app.providers.base import Capability, SessionConfig, VoiceProvider

logger = logging.getLogger(__name__)

OPENAI_WS_URL = "wss://api.openai.com/v1/realtime"
DEFAULT_MODEL = "gpt-realtime-2"


class OpenAIRealtimeProvider(VoiceProvider):
    capabilities: frozenset[str] = frozenset({Capability.TOOL_CALL})

    def __init__(self) -> None:
        self._ws: websockets.WebSocketClientProtocol | None = None
        self._config: SessionConfig | None = None
        self._recv_task: asyncio.Task | None = None
        self._current_item_id: str | None = None
        self._last_transcript: str = ""
        self._last_user_transcript: str = ""
        # Function call accumulation state
        self._fn_call_item_id: str | None = None
        self._fn_call_name: str | None = None
        self._fn_call_args: str = ""

    async def connect(self, session_config: SessionConfig) -> None:
        self._config = session_config
        base_url = session_config.base_url or OPENAI_WS_URL
        model = session_config.model or DEFAULT_MODEL

        headers = {"Authorization": f"Bearer {session_config.api_key}"}

        url = f"{base_url}?model={model}"
        self._ws = await websockets.connect(url, extra_headers=headers)

        # Configure session (GA format)
        session_payload: dict = {
            "type": "realtime",
            "output_modalities": ["audio"],
            "instructions": session_config.system_prompt,
            "audio": {
                "input": {
                    "format": {"type": "audio/pcm", "rate": 24000},
                    "turn_detection": {"type": "semantic_vad"},
                    "transcription": {"model": "whisper-1"},
                },
                "output": {
                    "format": {"type": "audio/pcm", "rate": 24000},
                },
            },
        }
        if session_config.tools:
            session_payload["tools"] = session_config.tools
            session_payload["tool_choice"] = "auto"
        await self._ws.send(
            json.dumps({"type": "session.update", "session": session_payload})
        )

        # Pre-populate conversation with prior turns so the model retains
        # context across a model switch (Task 14.5). Without this, switching
        # GLM → OpenAI starts a fresh OpenAI session with no memory of the
        # earlier conversation. User-side placeholder "[語音]" is sent as-is;
        # OpenAI tolerates it but cannot recover what the user actually asked
        # — full fix needs Whisper transcription on the GLM side.
        for turn in session_config.get_history():
            role = turn.get("role")
            content = turn.get("content", "")
            if not content or role not in ("user", "assistant"):
                continue
            content_type = "input_text" if role == "user" else "text"
            await self._ws.send(
                json.dumps(
                    {
                        "type": "conversation.item.create",
                        "item": {
                            "type": "message",
                            "role": role,
                            "content": [{"type": content_type, "text": content}],
                        },
                    }
                )
            )

        self._recv_task = asyncio.create_task(self._recv_loop())

    async def send_audio(self, chunk: bytes) -> None:
        if not self._ws:
            return
        # OpenAI needs 24kHz; upsample from 16kHz
        audio_24k = upsample_to_24k(chunk, from_hz=16000)
        await self._ws.send(
            json.dumps(
                {
                    "type": "input_audio_buffer.append",
                    "audio": b64_encode(audio_24k),
                }
            )
        )

    async def end_of_speech(self) -> None:
        if not self._ws:
            return
        await self._ws.send(json.dumps({"type": "input_audio_buffer.commit"}))
        await self._ws.send(json.dumps({"type": "response.create"}))

    async def interrupt(self) -> None:
        """Cancel current response generation."""
        if not self._ws:
            return
        await self._ws.send(json.dumps({"type": "response.cancel"}))

    async def truncate(self, item_id: str, audio_end_ms: int) -> None:
        """Notify OpenAI of actual playback end to keep context accurate."""
        if not self._ws:
            return
        await self._ws.send(
            json.dumps(
                {
                    "type": "conversation.item.truncate",
                    "item_id": item_id,
                    "content_index": 0,
                    "audio_end_ms": audio_end_ms,
                }
            )
        )

    async def disconnect(self) -> None:
        if self._recv_task:
            self._recv_task.cancel()
            self._recv_task = None
        if self._ws:
            await self._ws.close()
            self._ws = None

    async def _recv_loop(self) -> None:
        try:
            async for raw in self._ws:
                event = json.loads(raw)
                await self._handle_event(event)
        except websockets.ConnectionClosed:
            logger.info("OpenAI WS closed")
        except Exception as e:
            if hasattr(self, "on_error"):
                await self.on_error(e)

    async def _execute_function_call(self) -> None:
        if not self._ws or not self._fn_call_item_id or not self._fn_call_name:
            return
        from app.tools.executor import execute
        try:
            args = json.loads(self._fn_call_args) if self._fn_call_args else {}
        except json.JSONDecodeError:
            args = {}
        logger.info("Executing tool: %s args=%s", self._fn_call_name, args)
        result = await execute(self._fn_call_name, args)
        # Send function result back to OpenAI
        await self._ws.send(json.dumps({
            "type": "conversation.item.create",
            "item": {
                "type": "function_call_output",
                "call_id": self._fn_call_item_id,
                "output": result,
            },
        }))
        # Ask OpenAI to continue generating the response
        await self._ws.send(json.dumps({"type": "response.create"}))
        self._fn_call_item_id = None
        self._fn_call_name = None
        self._fn_call_args = ""

    async def _handle_event(self, event: dict) -> None:
        etype = event.get("type", "")

        if etype in ("response.audio.delta", "response.output_audio.delta"):
            audio_bytes = b64_decode(event["delta"])
            if hasattr(self, "on_audio_chunk"):
                await self.on_audio_chunk(audio_bytes)

        elif etype in ("response.output_item.added", "response.output_item.created"):
            item = event.get("item", {})
            if item.get("type") == "message":
                self._current_item_id = item.get("id")
            elif item.get("type") == "function_call":
                self._fn_call_item_id = item.get("call_id")
                self._fn_call_name = item.get("name")
                self._fn_call_args = ""

        elif etype == "response.function_call_arguments.delta":
            self._fn_call_args += event.get("delta", "")

        elif etype == "response.function_call_arguments.done":
            await self._execute_function_call()

        elif etype == "input_audio_buffer.speech_started":
            # Server VAD detected user speech — barge-in
            if hasattr(self, "on_interrupted"):
                await self.on_interrupted()

        elif etype in ("response.audio_transcript.done", "response.output_audio_transcript.done"):
            # Server emits full assistant text once the audio reply is complete.
            # Buffered here so on_turn_end can record it into session history
            # (otherwise model switching would lose all OpenAI conversation
            # context — see Issue #6 / Task 14.5).
            self._last_transcript = event.get("transcript", "")

        elif etype == "conversation.item.input_audio_transcription.completed":
            # Whisper-transcribed user speech. Captured for session history
            # so a follow-up GLM session knows what the user actually asked.
            self._last_user_transcript = event.get("transcript", "")

        elif etype == "response.done":
            text = self._last_transcript
            user_text = self._last_user_transcript
            self._last_transcript = ""
            self._last_user_transcript = ""
            if hasattr(self, "on_turn_end"):
                await self.on_turn_end(text, user_text)

        elif etype == "error":
            error = event.get("error", {})
            error_msg = error.get("message", "Unknown error")
            # Truncation errors are non-fatal; other errors propagate
            if error.get("code") == "conversation_item_not_found" or "shorter than" in error_msg:
                logger.warning("OpenAI non-fatal error: %s", error_msg)
            elif hasattr(self, "on_error"):
                await self.on_error(RuntimeError(error_msg))
