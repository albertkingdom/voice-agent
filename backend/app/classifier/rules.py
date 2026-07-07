import logging

logger = logging.getLogger(__name__)

_TOOL_CALL_KEYWORDS = [
    # Chinese
    "查", "搜尋", "搜索", "計算", "幫我找", "找一下", "找找", "查詢", "查一下",
    "天氣", "匯率", "股價", "新聞", "最新", "現在幾點", "時間",
    # English
    "search", "look up", "find", "calculate", "weather", "news",
    "what time", "exchange rate", "stock price",
]


def has_keyword_match(transcript: str) -> bool:
    """Pure keyword matching helper, used by EmbeddingClassifier as a low-confidence fallback."""
    lower = transcript.lower()
    return any(kw in lower for kw in _TOOL_CALL_KEYWORDS)
