"""Batched free async translator using Google clients5 with MyMemory fallback (requires httpx).

Exports: GOOGLE_CLIENTS5_URL, MYMEMORY_URL, is_predominantly_cyrillic, detect_source_lang, translate_texts.
Inputs: Iterable of strings, target_lang, source_lang, optional skip_predicate and HTTP settings.
Returns: list[str] aligned with input order, keeping originals intact on failure.
"""

from __future__ import annotations

import asyncio
import re
import urllib.parse
from typing import Callable, Iterable

import httpx


GOOGLE_CLIENTS5_URL = "https://clients5.google.com/translate_a/t"
MYMEMORY_URL = "https://api.mymemory.translated.net/get"


def is_predominantly_cyrillic(text: str) -> bool:
    """Return True if at least 60% of alphabetic characters in `text` are Cyrillic."""
    cyrillic = len(re.findall(r"[\u0400-\u04FF]", text))
    other_alpha = len(re.findall(r"[A-Za-z\u0590-\u05FF\u0600-\u06FF]", text))
    total = cyrillic + other_alpha
    if total == 0:
        return False
    return (cyrillic / total) >= 0.6


def detect_source_lang(text: str) -> str:
    """Detect whether `text` is predominantly Cyrillic, Hebrew, Arabic, or Latin/English."""
    cyrillic = len(re.findall(r"[\u0400-\u04FF]", text))
    hebrew = len(re.findall(r"[\u0590-\u05FF]", text))
    arabic = len(re.findall(r"[\u0600-\u06FF]", text))
    latin = len(re.findall(r"[A-Za-z]", text))
    if cyrillic > 0 and cyrillic >= max(latin, hebrew, arabic):
        return "ru"
    if hebrew > 0 and hebrew >= latin:
        return "he"
    if arabic > 0 and arabic >= latin:
        return "ar"
    return "en"


def _extract_clients5_batch(payload: object, expected_len: int) -> list[str] | None:
    if not isinstance(payload, list) or len(payload) != expected_len:
        return None
    results: list[str] = []
    for entry in payload:
        val: str | None = None
        if isinstance(entry, str):
            val = entry.strip()
        elif isinstance(entry, (list, tuple)) and entry and isinstance(entry[0], str):
            val = entry[0].strip()
        if not val:
            return None
        results.append(val)
    return results


async def _fetch_clients5_batch(
    client: httpx.AsyncClient,
    items: list[str],
    *,
    source_lang: str = "auto",
    target_lang: str = "ru",
) -> list[str] | None:
    params: list[tuple[str, str]] = [
        ("client", "dict-chrome-ex"),
        ("sl", source_lang),
        ("tl", target_lang),
    ]
    params.extend(("q", item) for item in items)
    resp = await client.get(GOOGLE_CLIENTS5_URL, params=params)
    resp.raise_for_status()
    return _extract_clients5_batch(resp.json(), len(items))


async def _fetch_mymemory_single(
    client: httpx.AsyncClient,
    text: str,
    *,
    source_lang: str = "auto",
    target_lang: str = "ru",
) -> str | None:
    if len(text) > 480:
        return None
    src_lang = detect_source_lang(text) if source_lang.lower() == "auto" else source_lang
    if src_lang.lower() == target_lang.lower():
        return None
    resp = await client.get(
        MYMEMORY_URL,
        params={
            "q": text,
            "langpair": f"{src_lang}|{target_lang}",
        },
    )
    resp.raise_for_status()
    data = resp.json()
    if not isinstance(data, dict) or data.get("responseStatus") != 200:
        return None
    resp_data = data.get("responseData")
    if not isinstance(resp_data, dict):
        return None
    translated = resp_data.get("translatedText")
    if not isinstance(translated, str):
        return None
    stripped = translated.strip()
    if not stripped or "MYMEMORY WARNING" in stripped.upper():
        return None
    return stripped


async def translate_texts(
    texts: Iterable[str],
    *,
    target_lang: str = "ru",
    source_lang: str = "auto",
    skip_predicate: Callable[[str], bool] | None = None,
    timeout: float = 10.0,
    max_batch_chars: int = 1800,
    max_concurrency: int = 4,
    transport: httpx.AsyncBaseTransport | None = None,
) -> list[str]:
    """Translate an iterable of strings using free endpoints without LLM tokens.

    - Deduplicates identical normalized inputs and skips empty strings (plus strings
      matching `skip_predicate`, which defaults to `is_predominantly_cyrillic` for
      Russian targets).
    - Packs multiple items per GET request against Google Translate (`clients5.google.com`)
      with safe URL-length limits and falls back to per-item `clients5` / MyMemory on error.
    - Leaves original strings intact on total failure.
    """
    originals = [t if isinstance(t, str) else str(t or "") for t in texts]
    if not originals:
        return []

    effective_skip = skip_predicate
    if effective_skip is None and target_lang.lower().startswith("ru"):
        effective_skip = is_predominantly_cyrillic

    unique_to_translate: list[str] = []
    seen_norm: dict[str, str] = {}
    translated_map: dict[str, str] = {}

    for raw in originals:
        norm = re.sub(r"\s+", " ", raw).strip()
        seen_norm[raw] = norm
        if not norm or (effective_skip is not None and effective_skip(norm)):
            translated_map[norm] = raw
            continue
        if norm not in translated_map:
            translated_map[norm] = raw
            unique_to_translate.append(norm)

    if not unique_to_translate:
        return originals

    batches: list[list[str]] = []
    cur_batch: list[str] = []
    cur_chars = 0
    cur_encoded_chars = 0
    for item in unique_to_translate:
        item_len = len(item)
        item_encoded_len = len(urllib.parse.quote(item, safe="")) + 4
        if cur_batch and (
            len(cur_batch) >= 20
            or cur_chars + item_len > max_batch_chars
            or cur_encoded_chars + item_encoded_len > 3500
        ):
            batches.append(cur_batch)
            cur_batch = [item]
            cur_chars = item_len
            cur_encoded_chars = item_encoded_len
        else:
            cur_batch.append(item)
            cur_chars += item_len
            cur_encoded_chars += item_encoded_len
    if cur_batch:
        batches.append(cur_batch)

    sem = asyncio.Semaphore(max(1, max_concurrency))

    async def _translate_single(
        client: httpx.AsyncClient,
        item: str,
        *,
        try_clients5: bool = True,
    ) -> None:
        if try_clients5:
            try:
                async with sem:
                    res_list = await _fetch_clients5_batch(
                        client,
                        [item],
                        source_lang=source_lang,
                        target_lang=target_lang,
                    )
                if res_list and res_list[0]:
                    translated_map[item] = res_list[0]
                    return
            except Exception:
                pass
        try:
            async with sem:
                mm_res = await _fetch_mymemory_single(
                    client,
                    item,
                    source_lang=source_lang,
                    target_lang=target_lang,
                )
            if mm_res:
                translated_map[item] = mm_res
        except Exception:
            pass

    async def _translate_batch(client: httpx.AsyncClient, batch: list[str]) -> None:
        rate_limited = False
        try:
            async with sem:
                res_list = await _fetch_clients5_batch(
                    client,
                    batch,
                    source_lang=source_lang,
                    target_lang=target_lang,
                )
            if res_list is not None:
                for src_item, translated in zip(batch, res_list):
                    translated_map[src_item] = translated
                return
        except httpx.HTTPStatusError as exc:
            if exc.response is not None and exc.response.status_code == 429:
                rate_limited = True
        except Exception:
            pass

        if rate_limited:
            await asyncio.gather(
                *(_translate_single(client, item, try_clients5=False) for item in batch)
            )
            return

        if len(batch) > 1:
            await asyncio.gather(
                *(_translate_single(client, item, try_clients5=True) for item in batch)
            )
        else:
            await _translate_single(client, batch[0], try_clients5=False)

    try:
        async with httpx.AsyncClient(
            timeout=timeout,
            transport=transport,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
                )
            },
        ) as client:
            await asyncio.gather(*(_translate_batch(client, batch) for batch in batches))
    except Exception:
        pass

    return [translated_map.get(seen_norm[raw], raw) for raw in originals]
