import os
from typing import TYPE_CHECKING

from app.providers.base import VoiceProvider, SessionConfig
from app.providers.openai_realtime import OpenAIRealtimeProvider
from app.providers.ultravox_stub import UltravoxProvider

LOCAL_VLLM_BASE_URL = os.getenv("LOCAL_MODEL_URL", "ws://vllm-omni:8000/v1/realtime")
LOCAL_MODEL_NAME = os.getenv("LOCAL_MODEL_NAME", "qwen2.5-omni-3b")

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")


PROVIDER_CATALOG: dict[str, dict] = {
    "openai": {
        "label": "OpenAI Realtime",
        "type": "cloud",
        "model": "gpt-4o-realtime-preview",
        "requires_key": True,
    },
    "qwen-local": {
        "label": "Qwen2.5-Omni 3B (local)",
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
        if provider_id in ("openai", "qwen-local"):
            return OpenAIRealtimeProvider()
        if provider_id == "ultravox":
            return UltravoxProvider()
        raise ValueError(f"Unknown provider: {provider_id}")

    def build_session_config(
        self,
        session_id: str,
        provider_id: str,
        history: list[dict],
    ) -> SessionConfig:
        catalog = PROVIDER_CATALOG.get(provider_id, {})
        model = catalog.get("model", provider_id)

        base_url = ""
        if provider_id == "qwen-local":
            base_url = LOCAL_VLLM_BASE_URL

        return SessionConfig(
            session_id=session_id,
            model=model,
            api_key=OPENAI_API_KEY,
            base_url=base_url,
            history=history,
        )

    def catalog(self) -> dict[str, dict]:
        return PROVIDER_CATALOG


registry = ProviderRegistry()
