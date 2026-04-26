from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Awaitable, Callable


@dataclass
class SessionConfig:
    session_id: str
    model: str
    system_prompt: str = "You are a helpful assistant."
    history: list[dict] = field(default_factory=list)
    api_key: str = ""
    base_url: str = ""


class VoiceProvider(ABC):
    on_audio_chunk: Callable[[bytes], Awaitable[None]]
    on_turn_end: Callable[[], Awaitable[None]]
    on_interrupted: Callable[[], Awaitable[None]]
    on_error: Callable[[Exception], Awaitable[None]]

    @abstractmethod
    async def connect(self, session_config: SessionConfig) -> None: ...

    @abstractmethod
    async def send_audio(self, chunk: bytes) -> None: ...

    async def end_of_speech(self) -> None:
        """Called when user stops speaking. Override to commit audio and request response."""

    @abstractmethod
    async def interrupt(self) -> None: ...

    @abstractmethod
    async def disconnect(self) -> None: ...
