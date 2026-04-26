import asyncio

from fastapi import APIRouter

from app.providers.registry import registry
from app.router.auto_router import _ping_local

router = APIRouter()


@router.get("/models")
async def list_models():
    local_ok = await _ping_local()
    models = []
    for pid, info in registry.catalog().items():
        entry = {
            "id": pid,
            "label": info["label"],
            "type": info["type"],
            "requires_key": info.get("requires_key", False),
            "available": True,
        }
        if info.get("unavailable"):
            entry["available"] = False
        elif info["type"] == "local" and pid != "ultravox":
            entry["available"] = local_ok
        models.append(entry)

    return {"models": models}
