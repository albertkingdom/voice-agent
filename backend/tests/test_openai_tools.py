"""Unit tests for Section 8.3: OpenAIRealtimeProvider.connect() includes tools"""
import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest


@pytest.mark.asyncio
async def test_connect_without_tools_no_tools_field():
    from app.providers.base import SessionConfig
    from app.providers.openai_realtime import OpenAIRealtimeProvider

    sent_messages = []

    mock_ws = AsyncMock()
    mock_ws.send = AsyncMock(side_effect=lambda m: sent_messages.append(m))
    mock_ws.__aiter__ = MagicMock(return_value=iter([]))

    config = SessionConfig(
        session_id="test-1",
        model="gpt-4o-realtime-preview",
        api_key="sk-test",
        tools=[],
    )

    with patch("websockets.connect", return_value=mock_ws):
        p = OpenAIRealtimeProvider()
        p.on_audio_chunk = AsyncMock()
        p.on_turn_end = AsyncMock()
        p.on_interrupted = AsyncMock()
        p.on_error = AsyncMock()
        await p.connect(config)

    session_update = next(
        json.loads(m) for m in sent_messages if json.loads(m).get("type") == "session.update"
    )
    assert "tools" not in session_update["session"]
    assert "tool_choice" not in session_update["session"]


@pytest.mark.asyncio
async def test_connect_with_tools_includes_tools_field():
    from app.providers.base import SessionConfig
    from app.providers.openai_realtime import OpenAIRealtimeProvider

    sent_messages = []

    mock_ws = AsyncMock()
    mock_ws.send = AsyncMock(side_effect=lambda m: sent_messages.append(m))
    mock_ws.__aiter__ = MagicMock(return_value=iter([]))

    tools = [
        {
            "type": "function",
            "name": "get_weather",
            "description": "Get weather",
            "parameters": {"type": "object", "properties": {}, "required": []},
        }
    ]
    config = SessionConfig(
        session_id="test-2",
        model="gpt-4o-realtime-preview",
        api_key="sk-test",
        tools=tools,
    )

    with patch("websockets.connect", return_value=mock_ws):
        p = OpenAIRealtimeProvider()
        p.on_audio_chunk = AsyncMock()
        p.on_turn_end = AsyncMock()
        p.on_interrupted = AsyncMock()
        p.on_error = AsyncMock()
        await p.connect(config)

    session_update = next(
        json.loads(m) for m in sent_messages if json.loads(m).get("type") == "session.update"
    )
    assert session_update["session"]["tools"] == tools
    assert session_update["session"]["tool_choice"] == "auto"
