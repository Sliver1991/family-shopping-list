"""Gemini structured JSON parser for WhatsApp shopping messages (free -> paid key fallback)."""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Callable, Sequence

from google.genai import errors as genai_errors
from pydantic import BaseModel, Field

from webapp.vendor.gemini_client import create_gemini_client, generate_json_with_retry
from webapp.vendor.win_runtime import get_env_var

DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
FREE_API_KEY_ENV = "GEMINI_API_KEY"
PAID_API_KEY_ENV = "GEMINI_API_KEY_PAID"
CUSTOM_RULES_ENV = "GEMINI_CUSTOM_RULES"

_FALLBACK_KEYWORDS = (
    "resource_exhausted",
    "unavailable",
    "overloaded",
    "rate_limit",
    "rate limit",
    "quota",
    "busy",
    "too many requests",
    "deadline",
    "timed out",
    "timeout",
    "503",
    "502",
    "504",
    "429",
)

_SYSTEM_INSTRUCTION = """You extract shopping list items from family WhatsApp messages (Hebrew, Russian, or English).

Rules:
1. Return ONLY items that should actually be bought, as JSON matching the schema {"items": [{"name": "...", "quantity": "...", "description": "..."}]}.
2. Remove greetings, filler, conversation, and miscellaneous wording.
3. Ignore messages that are NOT shopping requests or are negative instructions (e.g. "don't buy X", "не покупай...", "I'll make it myself", questions, confirmations). For those, return {"items": []}.
4. CRITICAL — Reuse exact existing catalog names whenever an item matches one in the provided catalog list!
   - Match spelling variants, singular/plural, missing brand qualifiers, AND cross-language equivalents between Russian and Hebrew (e.g., if "נקניקיות" is in the catalog and the message says "сосиски", output name="נקניקיות").
   - Copy the matched catalog name verbatim (exact spelling and script).
   - Only invent a new name if no reasonable match exists in the catalog.
5. Fields:
   - "name": concise base item name (exact catalog name if matched).
   - "quantity": only when explicitly specified (e.g. "2", "3 packs", "500g"). Otherwise "".
   - "description": extra details from the message such as brand, flavor, variant, size, or store hint (e.g. "organic", "2% fat", "500g", "sliced", "from bakery"). If none, "".
6. Do NOT invent quantities or descriptions that aren't in the message."""


def _build_system_instruction(custom_rules: str | None = None) -> str:
    extra = (custom_rules or "").strip()
    if not extra:
        return _SYSTEM_INSTRUCTION
    return f"{_SYSTEM_INSTRUCTION}\n\nAdditional household rules:\n{extra}"

_logger = logging.getLogger(__name__)


class ParsedGroceryItem(BaseModel):
    name: str
    quantity: str = ""
    description: str = ""


class ParsedGroceryList(BaseModel):
    items: list[ParsedGroceryItem] = Field(default_factory=list)


def _is_fallback_worthy_error(exc: Exception) -> bool:
    """Return True if a free-tier failure warrants falling back to the paid API key."""
    if isinstance(exc, (TimeoutError, ConnectionError)):
        return True
    if isinstance(exc, genai_errors.APIError):
        code = getattr(exc, "code", None)
        if isinstance(code, int) and code in {408, 429, 500, 502, 503, 504}:
            return True
    text = str(exc).lower()
    return any(kw in text for kw in _FALLBACK_KEYWORDS)


def _build_prompt(message_text: str, existing_items: Sequence[str]) -> str:
    catalog_lines = "\n".join(f"- {name}" for name in existing_items if str(name).strip())
    if not catalog_lines:
        catalog_lines = "(catalog is currently empty)"
    return (
        f"Existing catalog items:\n{catalog_lines}\n\n"
        f"WhatsApp message:\n\"\"\"\n{message_text.strip()}\n\"\"\""
    )


def _normalize_output(raw: Any) -> list[dict[str, str]]:
    if isinstance(raw, dict):
        raw_items = raw.get("items")
    elif isinstance(raw, list):
        raw_items = raw
    else:
        return []
    if not isinstance(raw_items, list):
        return []

    cleaned: list[dict[str, str]] = []
    for entry in raw_items:
        if not isinstance(entry, dict):
            continue
        name = str(entry.get("name") or "").strip()
        if not name:
            continue
        quantity = str(entry.get("quantity") or "").strip()
        description = str(entry.get("description") or "").strip()
        cleaned.append(
            {
                "name": name,
                "quantity": quantity,
                "description": description,
            }
        )
    return cleaned


def parse_grocery_message_sync(
    message_text: str,
    existing_items: Sequence[str],
    *,
    model: str = DEFAULT_GEMINI_MODEL,
    free_api_key: str | None = None,
    paid_api_key: str | None = None,
    custom_rules: str | None = None,
    client_factory: Callable[[str], Any] | None = None,
    log: Callable[[str], None] = print,
) -> list[dict[str, str]]:
    """Parse a WhatsApp shopping message into structured items using Gemini JSON mode.

    Tries `GEMINI_API_KEY` (free tier) first and falls back to `GEMINI_API_KEY_PAID`
    when the free tier responds with a busy/overloaded/rate-limit/unavailable error.
    """
    text = (message_text or "").strip()
    if not text:
        return []

    free_key = (free_api_key if free_api_key is not None else get_env_var(FREE_API_KEY_ENV)) or ""
    paid_key = (paid_api_key if paid_api_key is not None else get_env_var(PAID_API_KEY_ENV)) or ""
    free_key = free_key.strip()
    paid_key = paid_key.strip()
    resolved_rules = (custom_rules if custom_rules is not None else get_env_var(CUSTOM_RULES_ENV)) or ""

    if not free_key and not paid_key:
        raise ValueError(
            f"Missing Gemini API keys: set '{FREE_API_KEY_ENV}' (and optionally '{PAID_API_KEY_ENV}')."
        )

    factory = client_factory or (lambda key: create_gemini_client(api_key=key, timeout_ms=30000))
    prompt = _build_prompt(text, existing_items)
    system_instruction = _build_system_instruction(resolved_rules)

    def _call(key: str, *, label: str, max_retries: int, base_delay: float) -> Any:
        client = factory(key)
        return generate_json_with_retry(
            client,
            model=model,
            contents=prompt,
            response_schema=ParsedGroceryList,
            system_instruction=system_instruction,
            temperature=0.1,
            max_retries=max_retries,
            base_delay=base_delay,
            max_delay=12.0 if label == "WAHA-free" else 20.0,
            jitter=1.0,
            label=label,
            logger=_logger,
        )

    if free_key:
        try:
            raw = _call(free_key, label="WAHA-free", max_retries=2, base_delay=2.0)
            return _normalize_output(raw)
        except Exception as exc:
            if paid_key and paid_key != free_key and _is_fallback_worthy_error(exc):
                log(
                    f"[WAHA-Gemini] Free tier busy/overloaded ({type(exc).__name__}: {str(exc)[:140]}); "
                    f"falling back to {PAID_API_KEY_ENV}..."
                )
            else:
                raise

    raw = _call(paid_key, label="WAHA-paid", max_retries=3, base_delay=3.0)
    return _normalize_output(raw)


async def parse_grocery_message(
    message_text: str,
    existing_items: Sequence[str],
    *,
    model: str = DEFAULT_GEMINI_MODEL,
    free_api_key: str | None = None,
    paid_api_key: str | None = None,
    custom_rules: str | None = None,
    client_factory: Callable[[str], Any] | None = None,
    log: Callable[[str], None] = print,
) -> list[dict[str, str]]:
    """Async wrapper running `parse_grocery_message_sync` in a worker thread."""
    return await asyncio.to_thread(
        parse_grocery_message_sync,
        message_text,
        existing_items,
        model=model,
        free_api_key=free_api_key,
        paid_api_key=paid_api_key,
        custom_rules=custom_rules,
        client_factory=client_factory,
        log=log,
    )
