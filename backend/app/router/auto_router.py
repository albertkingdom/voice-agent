import asyncio
import logging
import os

import httpx

logger = logging.getLogger(__name__)

LOCAL_HEALTH_URL = os.getenv("LOCAL_MODEL_HEALTH_URL", "http://glm-4-voice:8000/health")
PREFER_LOCAL = os.getenv("MODEL_PREFERENCE", "auto") == "prefer_local"
PREFER_CLOUD = os.getenv("MODEL_PREFERENCE", "auto") == "prefer_cloud"
HEALTH_TIMEOUT = 2.0


async def _ping_local() -> bool:
    try:
        async with httpx.AsyncClient(timeout=HEALTH_TIMEOUT) as client:
            resp = await client.get(LOCAL_HEALTH_URL)
            return resp.status_code == 200
    except Exception:
        return False


class AutoModelRouter:
    async def resolve(self) -> tuple[str, str]:
        """
        Returns (provider_id, reason).
        Decision logic:
          prefer_cloud → always cloud
          prefer_local → local if healthy, else error
          auto → local if healthy, else cloud if OPENAI_API_KEY set, else error
        """
        if PREFER_CLOUD:
            return "openai", "prefer_cloud setting"

        local_ok = await _ping_local()

        if PREFER_LOCAL:
            if local_ok:
                return "glm4-local", "local model healthy"
            return "error", "prefer_local set but local model unavailable"

        # auto: local-first
        if local_ok:
            return "glm4-local", "local model healthy (auto)"

        if os.getenv("OPENAI_API_KEY", ""):
            return "openai", "local unavailable, fallback to cloud"

        return "error", "no available provider (set OPENAI_API_KEY or start local model)"


auto_router = AutoModelRouter()
