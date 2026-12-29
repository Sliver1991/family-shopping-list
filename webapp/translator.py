"""Dynamic item name translation using configurable Settings rules and free_translator."""

from __future__ import annotations

import re

import httpx

from webapp.settings import DEFAULT_TRANSLATIONS, get_language_info, normalize_lang_code
from webapp.vendor.free_translator import GOOGLE_CLIENTS5_URL, translate_texts

_CYRILLIC_CODES = frozenset({"ru", "uk", "bg", "sr", "be", "kk", "ky", "mk", "mn"})
_ARABIC_CODES = frozenset({"ar", "fa", "ur", "ps"})
_LATIN_CODES = frozenset(
    {
        "en", "fr", "es", "de", "it", "pt", "pl", "nl", "tr", "vi",
        "ro", "cs", "hu", "sv", "no", "da", "fi", "hr", "sk", "sl",
        "lt", "lv", "et", "id", "ms", "tl", "sw", "af", "az", "bs",
        "ca", "eu", "gl", "is", "ga", "so", "sq", "uz",
    }
)


def _detect_script_lang(text: str, configured_sources: set[str]) -> tuple[str, bool]:
    """Detect source language from Unicode script.

    Returns ``(lang_code, is_ambiguous)``. When multiple configured source languages
    share the detected script (e.g. ``en`` and ``fr`` both using Latin), callers should
    confirm the exact language via ``_detect_lang_via_clients5``.
    """
    counts = {
        "hebrew": len(re.findall(r"[\u0590-\u05FF]", text)),
        "cyrillic": len(re.findall(r"[\u0400-\u04FF]", text)),
        "arabic": len(re.findall(r"[\u0600-\u06FF]", text)),
        "kana": len(re.findall(r"[\u3040-\u30FF]", text)),
        "hangul": len(re.findall(r"[\uAC00-\uD7AF]", text)),
        "cjk": len(re.findall(r"[\u4E00-\u9FFF]", text)),
        "greek": len(re.findall(r"[\u0370-\u03FF]", text)),
        "georgian": len(re.findall(r"[\u10A0-\u10FF]", text)),
        "armenian": len(re.findall(r"[\u0530-\u058F]", text)),
        "devanagari": len(re.findall(r"[\u0900-\u097F]", text)),
        "thai": len(re.findall(r"[\u0E00-\u0E7F]", text)),
        "latin": len(re.findall(r"[A-Za-z\u00C0-\u024F]", text)),
    }

    dominant_script, dominant_count = max(counts.items(), key=lambda kv: kv[1])
    if dominant_count == 0:
        return ("en", False)

    if dominant_script == "hebrew":
        if "yi" in configured_sources and "he" not in configured_sources:
            return ("yi", False)
        if "he" in configured_sources and "yi" in configured_sources:
            return ("he", True)
        return ("he", False)

    if dominant_script == "cyrillic":
        if "uk" in configured_sources and re.search(r"[іїєґІЇЄҐ]", text):
            return ("uk", False)
        configured_cyr = [c for c in _CYRILLIC_CODES if c in configured_sources]
        if len(configured_cyr) == 1:
            return (configured_cyr[0], False)
        if len(configured_cyr) > 1:
            return ("ru" if "ru" in configured_cyr else configured_cyr[0], True)
        return ("ru", False)

    if dominant_script == "arabic":
        if "fa" in configured_sources and re.search(r"[\u067E\u0686\u0698\u06AF]", text):
            return ("fa", False)
        configured_ar = [c for c in _ARABIC_CODES if c in configured_sources]
        if len(configured_ar) == 1:
            return (configured_ar[0], False)
        if len(configured_ar) > 1:
            return ("ar" if "ar" in configured_ar else configured_ar[0], True)
        return ("ar", False)

    if dominant_script == "kana":
        return ("ja", False)
    if dominant_script == "hangul":
        return ("ko", False)
    if dominant_script == "cjk":
        if "zh-TW" in configured_sources and "zh-CN" not in configured_sources:
            return ("zh-TW", False)
        return ("zh-CN", False)
    if dominant_script == "greek":
        return ("el", False)
    if dominant_script == "georgian":
        return ("ka", False)
    if dominant_script == "armenian":
        return ("hy", False)
    if dominant_script == "devanagari":
        return ("hi", False)
    if dominant_script == "thai":
        return ("th", False)

    # Latin script
    configured_latin = [c for c in _LATIN_CODES if c in configured_sources]
    if len(configured_latin) == 1:
        return (configured_latin[0], False)
    if len(configured_latin) > 1:
        return ("en" if "en" in configured_latin else configured_latin[0], True)
    return ("en", False)


async def _detect_lang_via_clients5(
    text: str,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> str | None:
    """Query Google Translate clients5 (`sl=auto`) to identify the source language code."""
    try:
        async with httpx.AsyncClient(
            timeout=6.0,
            transport=transport,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
                )
            },
        ) as client:
            resp = await client.get(
                GOOGLE_CLIENTS5_URL,
                params=[
                    ("client", "dict-chrome-ex"),
                    ("sl", "auto"),
                    ("tl", "en"),
                    ("q", text),
                ],
            )
            resp.raise_for_status()
            payload = resp.json()
    except Exception:
        return None

    if isinstance(payload, list) and payload:
        first = payload[0]
        if isinstance(first, (list, tuple)) and len(first) >= 2 and isinstance(first[1], str):
            detected = normalize_lang_code(first[1])
            if detected:
                return detected
    return None


def _build_rule_map(rules: list[dict[str, str]] | None) -> dict[str, str]:
    active = rules if rules is not None else DEFAULT_TRANSLATIONS
    rule_map: dict[str, str] = {}
    for entry in active:
        src = normalize_lang_code(str(entry.get("source") or ""))
        dst = normalize_lang_code(str(entry.get("target") or ""))
        if src and dst and src != dst:
            rule_map[src] = dst
    return rule_map


def pick_translation_pair(
    text: str,
    rules: list[dict[str, str]] | None = None,
) -> tuple[str, str]:
    """Return ``(source_lang, target_lang)`` based on configured rules (defaults to RU↔HE, EN→HE)."""
    rule_map = _build_rule_map(rules)
    src, _ambiguous = _detect_script_lang(text, set(rule_map.keys()))
    if src in rule_map:
        return (src, rule_map[src])
    # Preserve fallback for callers using default rules on unknown scripts
    if rules is None:
        return (src, "he")
    info = get_language_info(src)
    label = f"{info['name']} ({info['short']})" if info else src
    raise ValueError(f"No translation rule configured for {label}. Add one in Settings → Languages.")


async def translate_item_name(
    text: str,
    *,
    rules: list[dict[str, str]] | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, str]:
    """Translate an item name according to active language rules."""
    cleaned = (text or "").strip()
    if not cleaned:
        raise ValueError("Text cannot be empty.")

    rule_map = _build_rule_map(rules)
    script_src, is_ambiguous = _detect_script_lang(cleaned, set(rule_map.keys()))
    source_lang = script_src
    if is_ambiguous:
        detected = await _detect_lang_via_clients5(cleaned, transport=transport)
        if detected:
            source_lang = detected

    target_lang = rule_map.get(source_lang)
    if not target_lang:
        info = get_language_info(source_lang)
        label = f"{info['name']} ({info['short']})" if info else source_lang
        raise ValueError(f"No translation rule configured for {label}. Add one in Settings → Languages.")

    results = await translate_texts(
        [cleaned],
        source_lang=source_lang,
        target_lang=target_lang,
        skip_predicate=lambda _: False,
        transport=transport,
    )
    src_info = get_language_info(source_lang)
    dst_info = get_language_info(target_lang)
    return {
        "original": cleaned,
        "translated": results[0] if results else cleaned,
        "source_lang": source_lang,
        "target_lang": target_lang,
        "source_short": src_info["short"] if src_info else source_lang.upper(),
        "target_short": dst_info["short"] if dst_info else target_lang.upper(),
    }
