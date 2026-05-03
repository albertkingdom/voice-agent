"""Unit tests for Section 8.1: filter_by_capabilities"""
import pytest


def test_filter_no_requirements():
    from app.providers.registry import ProviderRegistry

    reg = ProviderRegistry()
    result = reg.filter_by_capabilities(frozenset())
    # All non-auto, non-unavailable providers returned
    assert "openai" in result
    assert "glm4-local" in result
    assert "auto" not in result
    assert "ultravox" not in result  # marked unavailable


def test_filter_tool_call_requirement():
    from app.providers.base import Capability
    from app.providers.registry import ProviderRegistry

    reg = ProviderRegistry()
    result = reg.filter_by_capabilities(frozenset({Capability.TOOL_CALL}))
    assert "openai" in result
    assert "glm4-local" not in result


def test_filter_no_candidates():
    from app.providers.registry import ProviderRegistry

    reg = ProviderRegistry()
    result = reg.filter_by_capabilities(frozenset({"nonexistent_capability"}))
    assert result == []
