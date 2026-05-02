import logging

from app.router.capabilities import RequiredCapabilities

logger = logging.getLogger(__name__)

_TOOL_CALL_KEYWORDS = [
    # Chinese
    "查", "搜尋", "搜索", "計算", "幫我找", "找一下", "找找", "查詢", "查一下",
    "天氣", "匯率", "股價", "新聞", "最新", "現在幾點", "時間",
    # English
    "search", "look up", "find", "calculate", "weather", "news",
    "what time", "exchange rate", "stock price",
]


async def classify(transcript: str) -> RequiredCapabilities:
    """Classify whether this transcript requires tool call capability."""
    try:
        lower = transcript.lower()
        needs_tool = any(kw in lower for kw in _TOOL_CALL_KEYWORDS)
        return RequiredCapabilities(tool_call=needs_tool)
    except Exception:
        logger.exception("Classifier error — falling back to tool_call=True")
        return RequiredCapabilities(tool_call=True)
