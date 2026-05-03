import json
import logging
import os

import httpx

logger = logging.getLogger(__name__)

BRAVE_API_KEY = os.getenv("BRAVE_SEARCH_API_KEY", "")


async def execute(name: str, arguments: dict) -> str:
    """Execute a tool call and return a JSON string result."""
    try:
        if name == "get_weather":
            return await _get_weather(arguments)
        if name == "web_search":
            return await _web_search(arguments)
        return json.dumps({"error": f"Unknown tool: {name}"})
    except Exception:
        logger.exception("Tool execution failed: %s", name)
        return json.dumps({"error": f"Tool {name} execution failed"})


async def _get_weather(args: dict) -> str:
    city = args.get("city", "unknown")
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            resp = await client.get(
                f"https://wttr.in/{city}",
                params={"format": "j1"},
                headers={"Accept": "application/json"},
            )
            resp.raise_for_status()
            data = resp.json()
        current = data["current_condition"][0]
        area = data.get("nearest_area", [{}])[0]
        area_name = area.get("areaName", [{}])[0].get("value", city)
        return json.dumps({
            "city": area_name,
            "temperature_c": current["temp_C"],
            "feels_like_c": current["FeelsLikeC"],
            "condition": current["weatherDesc"][0]["value"],
            "humidity": current["humidity"] + "%",
            "wind_kmph": current["windspeedKmph"] + " km/h",
        }, ensure_ascii=False)
    except Exception:
        logger.exception("get_weather failed for city=%s", city)
        return json.dumps({"error": f"Could not fetch weather for {city}"})


async def _web_search(args: dict) -> str:
    query = args.get("query", "")
    if not BRAVE_API_KEY:
        return json.dumps({"error": "BRAVE_SEARCH_API_KEY not configured"})
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(
                "https://api.search.brave.com/res/v1/web/search",
                params={"q": query, "count": 5, "text_decorations": False},
                headers={
                    "Accept": "application/json",
                    "Accept-Encoding": "gzip",
                    "X-Subscription-Token": BRAVE_API_KEY,
                },
            )
            resp.raise_for_status()
            data = resp.json()
        results = [
            {"title": r.get("title", ""), "snippet": r.get("description", ""), "url": r.get("url", "")}
            for r in data.get("web", {}).get("results", [])
        ]
        return json.dumps({"query": query, "results": results}, ensure_ascii=False)
    except Exception:
        logger.exception("web_search failed for query=%s", query)
        return json.dumps({"error": f"Search failed for: {query}"})
