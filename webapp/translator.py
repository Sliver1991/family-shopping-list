"""Item name translation wrapper using vendored free_translator (RU↔HE, EN→HE)."""

from __future__ import annotations

import httpx

from webapp.vendor.free_translator import detect_source_lang, translate_texts


def pick_translation_pair(text: str) -> tuple[str, str]:
    """Return ``(source_lang, target_lang)`` following RU→HE, HE→RU, EN→HE rules."""
    src = detect_source_lang(text)
    if src == "ru":
        return ("ru", "he")
    if src == "he":
        return ("he", "ru")
    return (src, "he")


async def translate_item_name(
    text: str,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, str]:
    """Translate an item name according to family language rules."""
    cleaned = (text or "").strip()
    if not cleaned:
        raise ValueError("Text cannot be empty.")

    source_lang, target_lang = pick_translation_pair(cleaned)
    results = await translate_texts(
        [cleaned],
        source_lang=source_lang,
        target_lang=target_lang,
        skip_predicate=lambda _: False,
        transport=transport,
    )
    return {
        "original": cleaned,
        "translated": results[0] if results else cleaned,
        "source_lang": source_lang,
        "target_lang": target_lang,
    }
