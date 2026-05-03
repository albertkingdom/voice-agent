import os
from collections.abc import Callable

from app.providers.base import SessionConfig, VoiceProvider
from app.providers.glm4_voice import GLM4VoiceProvider
from app.providers.openai_realtime import OpenAIRealtimeProvider
from app.providers.ultravox_stub import UltravoxProvider

LOCAL_MODEL_URL = os.getenv("LOCAL_MODEL_URL", "http://glm-4-voice:8000")
LOCAL_MODEL_NAME = os.getenv("LOCAL_MODEL_NAME", "glm-4-voice-9b")

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")


PROVIDER_CATALOG: dict[str, dict] = {
    "openai": {
        "label": "OpenAI Realtime",
        "type": "cloud",
        "model": "gpt-4o-realtime-preview",
        "requires_key": True,
    },
    "glm4-local": {
        "label": "GLM-4-Voice 9B (local)",
        "type": "local",
        "model": LOCAL_MODEL_NAME,
        "requires_key": False,
    },
    "ultravox": {
        "label": "Ultravox (stub)",
        "type": "local",
        "model": "ultravox",
        "requires_key": False,
        "unavailable": True,
    },
    "auto": {
        "label": "Auto",
        "type": "auto",
        "model": "auto",
        "requires_key": False,
    },
}


class ProviderRegistry:
    def get_provider(self, provider_id: str) -> VoiceProvider:
        if provider_id == "openai":
            return OpenAIRealtimeProvider()
        if provider_id == "glm4-local":
            return GLM4VoiceProvider()
        if provider_id == "ultravox":
            return UltravoxProvider()
        raise ValueError(f"Unknown provider: {provider_id}")

    def build_session_config(
        self,
        session_id: str,
        provider_id: str,
        history: list[dict],
        get_history: Callable[[], list[dict]] | None = None,
    ) -> SessionConfig:
        catalog = PROVIDER_CATALOG.get(provider_id, {})
        model = catalog.get("model", provider_id)

        base_url = ""
        if provider_id == "glm4-local":
            base_url = LOCAL_MODEL_URL

        return SessionConfig(
            session_id=session_id,
            model=model,
            api_key=OPENAI_API_KEY,
            base_url=base_url,
            history=history,
            get_history=get_history or (lambda: history),
        )

    def filter_by_capabilities(self, required: frozenset[str]) -> list[str]:
        """Return provider IDs (excluding 'auto') that satisfy all required capabilities."""
        if not required:
            return [pid for pid in PROVIDER_CATALOG if pid != "auto"]
        result = []
        for pid, meta in PROVIDER_CATALOG.items():
            if pid == "auto" or meta.get("unavailable"):
                continue
            try:
                provider = self.get_provider(pid)
            except ValueError:
                continue
            if required.issubset(provider.capabilities):
                result.append(pid)
        return result

    def catalog(self) -> dict[str, dict]:
        return PROVIDER_CATALOG


registry = ProviderRegistry()
