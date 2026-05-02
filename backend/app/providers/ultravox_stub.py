from app.providers.base import SessionConfig, VoiceProvider


class UltravoxProvider(VoiceProvider):
    """Stub — not implemented in MVP. Reserved for future Ultravox self-hosted deployment."""

    async def connect(self, session_config: SessionConfig) -> None:
        raise NotImplementedError("UltravoxProvider is not implemented in this version.")

    async def send_audio(self, chunk: bytes) -> None:
        raise NotImplementedError

    async def interrupt(self) -> None:
        raise NotImplementedError

    async def disconnect(self) -> None:
        raise NotImplementedError
