import logging
import os

import httpx

from app.router.capabilities import RequiredCapabilities

logger = logging.getLogger(__name__)

LOCAL_HEALTH_URL = os.getenv("LOCAL_MODEL_HEALTH_URL", "http://glm-4-voice:8000/health")
PREFER_LOCAL = os.getenv("MODEL_PREFERENCE", "auto") == "prefer_local"
PREFER_CLOUD = os.getenv("MODEL_PREFERENCE", "auto") == "prefer_cloud"
HEALTH_TIMEOUT = 2.0

_LOCAL_PROVIDER = "glm4-local"
_CLOUD_PROVIDER = "openai"


async def _ping_local() -> bool:
    try:
        async with httpx.AsyncClient(timeout=HEALTH_TIMEOUT) as client:
            resp = await client.get(LOCAL_HEALTH_URL)
            return resp.status_code == 200
    except Exception:
        return False


class AutoModelRouter:
    async def resolve(
        self, required: RequiredCapabilities | None = None
    ) -> tuple[str, str]:
        """
        Returns (provider_id, reason).

        Routing order:
          1. Capability filter — exclude providers that lack required capabilities
          2. prefer_cloud / prefer_local / auto health-check within filtered set
        """
        from app.providers.registry import registry

        req = required or RequiredCapabilities()
        cap_set = req.as_frozenset()

        candidates = set(registry.filter_by_capabilities(cap_set))

        if not candidates:
            return "error", "no provider supports required capabilities"

        if PREFER_CLOUD:
            if _CLOUD_PROVIDER in candidates:
                return _CLOUD_PROVIDER, "prefer_cloud setting"
            return "error", "prefer_cloud set but cloud provider lacks required capabilities"

        local_ok = await _ping_local()

        if PREFER_LOCAL:
            if _LOCAL_PROVIDER in candidates and local_ok:
                return _LOCAL_PROVIDER, "local model healthy"
            if _LOCAL_PROVIDER not in candidates:
                # Local lacks required capability — capability overrides preference, fall back to cloud
                if _CLOUD_PROVIDER in candidates and os.getenv("OPENAI_API_KEY", ""):
                    logger.info("prefer_local override: local lacks required capabilities, routing to cloud")
                    return _CLOUD_PROVIDER, "local lacks required capabilities, fallback to cloud"
                return "error", "no capable provider available"
            return "error", "prefer_local set but local model unavailable"

        # auto: local-first within capable candidates
        if _LOCAL_PROVIDER in candidates and local_ok:
            return _LOCAL_PROVIDER, "local model healthy (auto)"

        if _CLOUD_PROVIDER in candidates and os.getenv("OPENAI_API_KEY", ""):
            return _CLOUD_PROVIDER, "local unavailable, fallback to cloud"

        if not local_ok:
            return "error", "no available provider (set OPENAI_API_KEY or start local model)"

        return "error", "no available provider with required capabilities"


auto_router = AutoModelRouter()
