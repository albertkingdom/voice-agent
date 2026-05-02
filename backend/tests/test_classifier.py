"""Unit tests for Section 8.2: rule-based classifier"""
import pytest


@pytest.mark.asyncio
async def test_tool_call_keywords_chinese():
    from app.classifier import classify

    result = await classify("幫我查一下今天天氣")
    assert result.tool_call is True


@pytest.mark.asyncio
async def test_tool_call_keywords_english():
    from app.classifier import classify

    result = await classify("search for the latest news about AI")
    assert result.tool_call is True


@pytest.mark.asyncio
async def test_general_conversation():
    from app.classifier import classify

    result = await classify("你好，今天心情不錯")
    assert result.tool_call is False


@pytest.mark.asyncio
async def test_empty_transcript():
    from app.classifier import classify

    result = await classify("")
    assert result.tool_call is False


@pytest.mark.asyncio
async def test_exception_fallback(monkeypatch):
    """Classifier exception must fallback to tool_call=True (safe fallback)."""
    import app.classifier.rules as rules_mod

    class _RaisingList:
        def __contains__(self, item):
            raise RuntimeError("simulated error")

    monkeypatch.setattr(rules_mod, "_TOOL_CALL_KEYWORDS", _RaisingList())
    result = await rules_mod.classify("anything")
    assert result.tool_call is True
