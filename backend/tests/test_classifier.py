"""Unit tests for Section 5: keyword-match fallback helper and classifier delegation."""
import pytest


def test_has_keyword_match_chinese():
    from app.classifier.rules import has_keyword_match

    assert has_keyword_match("查天氣") is True


def test_has_keyword_match_english():
    from app.classifier.rules import has_keyword_match

    assert has_keyword_match("search for the latest news about AI") is True


def test_has_keyword_match_no_match():
    from app.classifier.rules import has_keyword_match

    assert has_keyword_match("哈囉") is False


def test_has_keyword_match_exception_safe():
    """has_keyword_match itself doesn't need a fallback — errors here propagate
    to EmbeddingClassifier's own safe-fallback handling (see test_embedding_classifier.py)."""
    import app.classifier.rules as rules_mod

    class _RaisingList:
        def __iter__(self):
            raise RuntimeError("simulated error")

    original = rules_mod._TOOL_CALL_KEYWORDS
    rules_mod._TOOL_CALL_KEYWORDS = _RaisingList()
    try:
        with pytest.raises(RuntimeError):
            rules_mod.has_keyword_match("anything")
    finally:
        rules_mod._TOOL_CALL_KEYWORDS = original


@pytest.mark.asyncio
async def test_classify_delegates_to_embedding_classifier():
    """app.classifier.classify() delegates to the module-level EmbeddingClassifier
    instance (real model + trained weights — this is an integration smoke test)."""
    from app.classifier import classify

    result = await classify("幫我查一下今天天氣")
    assert result.tool_call is True

    result = await classify("你好，今天心情不錯")
    assert result.tool_call is False
