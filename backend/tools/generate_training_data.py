"""Bootstrap training/eval data for the embedding classifier via gpt-4o-mini.

Usage (from backend/):
    python -m tools.generate_training_data

Requires OPENAI_API_KEY in the environment (loaded from .env by the caller
or the shell). Writes:
    backend/data/classifier_training.jsonl
    backend/data/classifier_eval.jsonl
"""

import asyncio
import json
import logging
import os
import random
from pathlib import Path

import httpx

from app.classifier.rules import _TOOL_CALL_KEYWORDS

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)

_OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
_CHAT_URL = "https://api.openai.com/v1/chat/completions"
_MODEL = "gpt-4o-mini"
_TIMEOUT = 30.0
_MAX_RETRIES = 2  # in addition to the first attempt

_DATA_DIR = Path(__file__).resolve().parent.parent / "data"
_TRAINING_PATH = _DATA_DIR / "classifier_training.jsonl"
_EVAL_PATH = _DATA_DIR / "classifier_eval.jsonl"

_SYSTEM_PROMPT = (
    "你是訓練資料生成助手。你要生成的句子用來訓練一個二元分類器，"
    "判斷語音助理收到的 ASR transcript 是否需要呼叫外部工具（tool_call）。\n\n"
    "tool_call=True：使用者在請求即時外部資訊或計算，例如天氣、新聞、股價、匯率、"
    "現在幾點、計算、搜尋某個主題等 — 無論句子中是否包含「查」「搜尋」等關鍵字，"
    "只要語意上屬於這類即時查詢請求就算。\n"
    "tool_call=False：日常閒聊、問候、抒情、分享感受、聊天等，不需要查詢外部資料。\n\n"
    "只輸出 JSON 物件，格式為 {\"sentences\": [\"...\", \"...\"]}，不要有其他文字。"
    "句子須中英混合（部分中文、部分英文），語氣自然、長度多樣（5-20 字/字詞）。"
)

# category -> (label, prompt_template, must_contain_keyword)
_CATEGORIES: dict[str, dict] = {
    "pos_no_keyword": {
        "label": True,
        "must_contain_keyword": False,
        "forbid_keyword": True,
        "prompt": (
            "請生成 {n} 句「請求即時外部資訊或計算」(tool_call=True) 的句子，"
            "但絕對不能使用以下任何關鍵字或其明顯變形：{keywords}。"
            "改用語意相近但不同用詞的說法，例如「今天會下雨嗎」「東京現在很熱嗎」"
            "「幫我算一下這個多少錢」這種不含關鍵字但語意仍是查詢/計算請求的句子。"
        ),
    },
    "pos_keyword": {
        "label": True,
        "must_contain_keyword": True,
        "forbid_keyword": False,
        "prompt": (
            "請生成 {n} 句「請求即時外部資訊或計算」(tool_call=True) 的句子，"
            "句子中包含以下關鍵字其中之一：{keywords}。"
            "例如「查一下今天天氣」「搜尋最新新聞」「幫我查匯率」。"
        ),
    },
    "neg_hard": {
        "label": False,
        "must_contain_keyword": True,
        "forbid_keyword": False,
        "prompt": (
            "請生成 {n} 句「日常閒聊」(tool_call=False) 的句子，"
            "但句子中必須包含以下關鍵字其中之一：{keywords}（讓關鍵字出現在無關的語境中）。"
            "例如「我昨天沒時間出門」「我不想找藉口」「這件事我查過了沒什麼用」"
            "這種含關鍵字但實際上與查詢外部資料無關的閒聊句。"
        ),
    },
    "neg_plain": {
        "label": False,
        "must_contain_keyword": False,
        "forbid_keyword": False,
        "prompt": (
            "請生成 {n} 句一般日常閒聊、問候、抒情或分享感受的句子 (tool_call=False)，"
            "不需要查詢外部資料，例如「你好，今天心情不錯」「講個笑話給我聽」。"
        ),
    },
}

_TRAINING_TARGETS = {
    "pos_no_keyword": 170,
    "pos_keyword": 130,
    "neg_hard": 100,
    "neg_plain": 200,
}

_EVAL_TARGETS = {
    "pos_no_keyword": 15,
    "pos_keyword": 10,
    "neg_hard": 15,
    "neg_plain": 10,
}

_BATCH_SIZE = 20
_MAX_BATCHES_PER_CATEGORY_FACTOR = 3  # safety cap: target // batch_size * factor + margin


def _normalize(text: str) -> str:
    return text.strip().lower()


def _has_keyword(text: str) -> bool:
    lower = text.lower()
    return any(kw in lower for kw in _TOOL_CALL_KEYWORDS)


async def _call_llm(client: httpx.AsyncClient, prompt: str) -> list[str]:
    """Call gpt-4o-mini, retrying on failure. Returns [] if all attempts fail."""
    body = {
        "model": _MODEL,
        "messages": [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ],
        "response_format": {"type": "json_object"},
        "temperature": 1.0,
    }
    last_error: Exception | None = None
    for attempt in range(_MAX_RETRIES + 1):
        try:
            resp = await client.post(
                _CHAT_URL,
                headers={"Authorization": f"Bearer {_OPENAI_API_KEY}"},
                json=body,
            )
            resp.raise_for_status()
            content = resp.json()["choices"][0]["message"]["content"]
            parsed = json.loads(content)
            sentences = parsed.get("sentences", [])
            if not isinstance(sentences, list):
                raise ValueError("'sentences' is not a list")
            return [str(s) for s in sentences if isinstance(s, str) and s.strip()]
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            if attempt < _MAX_RETRIES:
                await asyncio.sleep(1.5 * (attempt + 1))
    logger.warning("LLM call failed after %d attempts, skipping batch: %s", _MAX_RETRIES + 1, last_error)
    return []


async def _generate_category(
    client: httpx.AsyncClient,
    category: str,
    target: int,
    exclude_normalized: set[str],
    seen_normalized: set[str],
) -> list[tuple[str, bool]]:
    spec = _CATEGORIES[category]
    keywords_str = "、".join(_TOOL_CALL_KEYWORDS)
    results: list[tuple[str, bool]] = []
    max_batches = max(3, (target // _BATCH_SIZE) * _MAX_BATCHES_PER_CATEGORY_FACTOR)

    for _ in range(max_batches):
        if len(results) >= target:
            break
        prompt = spec["prompt"].format(n=_BATCH_SIZE, keywords=keywords_str)
        sentences = await _call_llm(client, prompt)
        for text in sentences:
            norm = _normalize(text)
            if not norm or norm in seen_normalized or norm in exclude_normalized:
                continue
            if spec["must_contain_keyword"] and not _has_keyword(text):
                continue
            if spec["forbid_keyword"] and _has_keyword(text):
                continue
            seen_normalized.add(norm)
            results.append((text, spec["label"]))
            if len(results) >= target:
                break

    if len(results) < target:
        logger.warning(
            "Category %s only reached %d/%d samples after %d batches",
            category, len(results), target, max_batches,
        )
    return results


async def _generate_dataset(
    targets: dict[str, int], exclude_normalized: set[str]
) -> list[tuple[str, bool]]:
    seen_normalized: set[str] = set()
    dataset: list[tuple[str, bool]] = []
    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        for category, target in targets.items():
            rows = await _generate_category(client, category, target, exclude_normalized, seen_normalized)
            dataset.extend(rows)
    random.Random(42).shuffle(dataset)
    return dataset


def _write_jsonl(path: Path, rows: list[tuple[str, bool]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for text, label in rows:
            f.write(json.dumps({"text": text, "label": label}, ensure_ascii=False) + "\n")


def _report_stats(rows: list[tuple[str, bool]]) -> None:
    positives = [t for t, label in rows if label]
    no_keyword_positives = [t for t in positives if not _has_keyword(t)]
    ratio = (len(no_keyword_positives) / len(positives)) if positives else 0.0
    logger.info(
        "Generated %d samples (%d positive, %d negative). "
        "Positive-without-keyword ratio: %.1f%% (%d/%d)",
        len(rows), len(positives), len(rows) - len(positives),
        ratio * 100, len(no_keyword_positives), len(positives),
    )
    if ratio < 0.4:
        logger.warning("Positive-without-keyword ratio %.1f%% is below the 40%% target", ratio * 100)


async def main() -> None:
    if not _OPENAI_API_KEY:
        raise SystemExit("OPENAI_API_KEY is not set; cannot generate training data")

    logger.info("Generating training set...")
    training_rows = await _generate_dataset(_TRAINING_TARGETS, exclude_normalized=set())
    _write_jsonl(_TRAINING_PATH, training_rows)
    _report_stats(training_rows)
    logger.info("Wrote %d rows to %s", len(training_rows), _TRAINING_PATH)

    training_normalized = {_normalize(t) for t, _ in training_rows}
    logger.info("Generating eval set (disjoint from training set)...")
    eval_rows = await _generate_dataset(_EVAL_TARGETS, exclude_normalized=training_normalized)
    _write_jsonl(_EVAL_PATH, eval_rows)
    _report_stats(eval_rows)
    logger.info("Wrote %d rows to %s", len(eval_rows), _EVAL_PATH)

    overlap = training_normalized & {_normalize(t) for t, _ in eval_rows}
    if overlap:
        logger.warning("Eval/training overlap detected (%d rows) despite exclusion filter", len(overlap))
    else:
        logger.info("Eval set is disjoint from training set")


if __name__ == "__main__":
    asyncio.run(main())
