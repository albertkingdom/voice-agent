from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field


class Capability:
    TOOL_CALL = "tool_call"


@dataclass
class SessionConfig:
    session_id: str
    model: str
    system_prompt: str = "You are a helpful assistant."
    # Snapshot of history at session start. Use `get_history()` for the live
    # list (snapshot is kept for providers that only need it once at connect).
    history: list[dict] = field(default_factory=list)
    # Live accessor — providers that send history on every turn should call
    # this each time so accumulated turns are visible. Defaults to returning
    # the snapshot so providers that ignore history still work.
    get_history: Callable[[], list[dict]] = field(default=lambda: [])
    api_key: str = ""
    base_url: str = ""
    tools: list[dict] = field(default_factory=list)


class VoiceProvider(ABC):
    on_audio_chunk: Callable[[bytes], Awaitable[None]]
    on_turn_end: Callable[..., Awaitable[None]]  # (text, user_text="") — user_text optional
    on_interrupted: Callable[[], Awaitable[None]]
    on_error: Callable[[Exception], Awaitable[None]]

    # Set True in subclasses that perform their own end-of-speech detection.
    # voice.py uses this to skip creating the barge-in VAD for that provider.
    handles_own_vad: bool = False

    capabilities: frozenset[str] = frozenset()

    @abstractmethod
    async def connect(self, session_config: SessionConfig) -> None: ...

    @abstractmethod
    async def send_audio(self, chunk: bytes) -> None: ...

    async def end_of_speech(self) -> None:  # noqa: B027 - optional hook, intentionally non-abstract
        """Called when user stops speaking. Override to commit audio and request response."""

    @abstractmethod
    async def interrupt(self) -> None: ...

    @abstractmethod
    async def disconnect(self) -> None: ...
