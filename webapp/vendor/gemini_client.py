"""Retryable Google GenAI structured-JSON/text caller and thread-safe token/cost tracker (requires google-genai).

Exports: DEFAULT_API_KEY_ENV, create_gemini_client, GeminiTokenTracker,
is_fatal_gemini_error, generate_json_with_retry, generate_text_with_retry, split_balanced_batches.
Inputs: genai.Client, model name, contents, optional response_schema/system_instruction/thinking_level/retry opts.
Returns: parsed JSON payload, generated text str, genai.Client, bool fatal flag, balanced list[list[T]] batches, or token cost float.
"""

from __future__ import annotations

import json
import logging
import math
import os
import random
import re
import threading
import time
from collections.abc import Callable
from typing import Any, Sequence, TypeVar

from google import genai
from google.genai import errors as genai_errors
from google.genai import types

DEFAULT_API_KEY_ENV = "GEMINI_API_KEY"
FALLBACK_API_KEY_ENV = "GOOGLE_API_KEY"

_JSON_FENCE_RE = re.compile(
    r"^```(?:json)?\s*\r?\n?(.*?)\r?\n?```$",
    re.DOTALL | re.IGNORECASE,
)

_T = TypeVar("_T")
_DEFAULT_LOGGER = logging.getLogger(__name__)


def _strip_markdown_json_fences(raw_text: str) -> str:
    """Strip an outer markdown code fence (e.g. ```json ... ```) from a model response."""
    text = raw_text.strip()
    match = _JSON_FENCE_RE.match(text)
    return match.group(1).strip() if match else text


def create_gemini_client(
    *,
    api_key: str | None = None,
    env_var: str = DEFAULT_API_KEY_ENV,
    timeout_ms: int | None = None,
) -> genai.Client:
    """Create a `google.genai.Client` from an explicit key or environment variable."""
    key = api_key if api_key is not None else os.environ.get(env_var)
    if (not key or not key.strip()) and api_key is None and env_var == DEFAULT_API_KEY_ENV:
        key = os.environ.get(FALLBACK_API_KEY_ENV)
    if not key or not key.strip():
        if env_var == DEFAULT_API_KEY_ENV:
            raise ValueError(
                f"Missing Gemini API key: pass api_key= or set '{DEFAULT_API_KEY_ENV}' "
                f"(or '{FALLBACK_API_KEY_ENV}')."
            )
        raise ValueError(
            f"Missing Gemini API key: pass api_key= or set the '{env_var}' environment variable."
        )
    if timeout_ms is not None:
        return genai.Client(
            api_key=key.strip(),
            http_options=types.HttpOptions(timeout=timeout_ms),
        )
    return genai.Client(api_key=key.strip())


class GeminiTokenTracker:
    """Thread-safe accumulator for Gemini prompt, output, and thinking token usage."""

    def __init__(
        self,
        *,
        input_cost_per_m: float = 0.0,
        output_cost_per_m: float = 0.0,
        logger: logging.Logger | None = None,
    ) -> None:
        self._lock = threading.Lock()
        self._input_cost_per_m = float(input_cost_per_m)
        self._output_cost_per_m = float(output_cost_per_m)
        self._logger = logger
        self.input_tokens = 0
        self.output_tokens = 0
        self.thought_tokens = 0

    def record(self, usage: Any, label: str = "", *, log: bool = True) -> None:
        """Record token counts from a Gemini `usage_metadata` object."""
        if not usage:
            return
        in_tok = int(getattr(usage, "prompt_token_count", 0) or 0)
        out_tok = int(getattr(usage, "candidates_token_count", 0) or 0)
        thought_tok = int(getattr(usage, "thoughts_token_count", 0) or 0)

        with self._lock:
            self.input_tokens += in_tok
            self.output_tokens += out_tok
            self.thought_tokens += thought_tok

        if log and self._logger is not None:
            prefix = f"[Gemini {label} Tokens]" if label else "[Gemini Tokens]"
            self._logger.info(
                "%s In: %s | Out: %s | Thoughts: %s",
                prefix,
                f"{in_tok:,}",
                f"{out_tok:,}",
                f"{thought_tok:,}",
            )

    def merge_from(self, other: GeminiTokenTracker) -> None:
        """Add another tracker's accumulated counts into this tracker."""
        if other is self:
            return
        with other._lock:
            in_tok = other.input_tokens
            out_tok = other.output_tokens
            thought_tok = other.thought_tokens
        with self._lock:
            self.input_tokens += in_tok
            self.output_tokens += out_tok
            self.thought_tokens += thought_tok

    def estimate_cost(
        self,
        input_cost_per_m: float | None = None,
        output_cost_per_m: float | None = None,
    ) -> float:
        """Estimate total cost in USD using configured or overridden per-million token rates."""
        in_rate = self._input_cost_per_m if input_cost_per_m is None else float(input_cost_per_m)
        out_rate = self._output_cost_per_m if output_cost_per_m is None else float(output_cost_per_m)
        with self._lock:
            in_tok = self.input_tokens
            billable_out = self.output_tokens + self.thought_tokens
        return (in_tok / 1_000_000) * in_rate + (billable_out / 1_000_000) * out_rate

    @property
    def estimated_cost(self) -> float:
        """Estimated cost using the rates configured on this tracker."""
        return self.estimate_cost()


def is_fatal_gemini_error(exc: Exception) -> bool:
    """Return True for non-retryable 4xx Gemini API errors (excluding 408 and 429)."""
    if isinstance(exc, genai_errors.APIError):
        code = getattr(exc, "code", None)
        if isinstance(code, int) and 400 <= code < 500 and code not in {408, 429}:
            return True
    return False


def generate_json_with_retry(
    client: genai.Client,
    *,
    model: str,
    contents: Any,
    response_schema: Any | None = None,
    system_instruction: str | None = None,
    temperature: float = 0.1,
    top_p: float | None = 0.95,
    thinking_level: str | None = None,
    max_retries: int = 8,
    base_delay: float = 5.0,
    max_delay: float = 60.0,
    jitter: float = 3.0,
    trackers: Sequence[GeminiTokenTracker] | GeminiTokenTracker | None = None,
    label: str = "",
    logger: logging.Logger | None = None,
) -> Any:
    """Call Gemini with structured JSON output, exponential backoff retry, and token tracking."""
    log = logger or _DEFAULT_LOGGER
    config_kwargs: dict[str, Any] = {
        "response_mime_type": "application/json",
    }
    if response_schema is not None:
        config_kwargs["response_schema"] = response_schema
    if system_instruction is not None:
        config_kwargs["system_instruction"] = system_instruction
    if temperature is not None:
        config_kwargs["temperature"] = temperature
    if top_p is not None:
        config_kwargs["top_p"] = top_p
    if thinking_level is not None:
        config_kwargs["thinking_config"] = types.ThinkingConfig(thinking_level=thinking_level)

    config = types.GenerateContentConfig(**config_kwargs)

    if trackers is None:
        tracker_list: list[GeminiTokenTracker] = []
    elif isinstance(trackers, GeminiTokenTracker):
        tracker_list = [trackers]
    else:
        tracker_list = list(trackers)

    attempts = max(1, int(max_retries))
    tag = f"[{label}] " if label else ""

    for attempt in range(1, attempts + 1):
        try:
            log.info("%sQuerying %s (attempt %d/%d)...", tag, model, attempt, attempts)
            response = client.models.generate_content(
                model=model,
                contents=contents,
                config=config,
            )
            if not response.text or not response.text.strip():
                raise ValueError("Received empty response string from Gemini API.")

            cleaned_text = _strip_markdown_json_fences(response.text)
            if not cleaned_text:
                raise ValueError("Received empty JSON payload from Gemini API.")

            parsed = json.loads(cleaned_text)
            usage = getattr(response, "usage_metadata", None)
            for idx, tracker in enumerate(tracker_list):
                tracker.record(usage, label, log=(idx == 0))
            return parsed
        except KeyboardInterrupt:
            raise
        except Exception as exc:
            if is_fatal_gemini_error(exc):
                log.error("%sFatal Gemini API error (not retrying): %s", tag, exc)
                raise
            if attempt >= attempts:
                log.error("%sExhausted %d retries. Last error: %s", tag, attempts, exc)
                raise

            delay = min(max_delay, (base_delay * (2 ** (attempt - 1))) + random.uniform(0.0, jitter))
            log.warning("%sTransient Gemini error: %s. Retrying in %.1fs...", tag, exc, delay)
            time.sleep(delay)

    raise RuntimeError(f"Gemini JSON call {label or model} failed unexpectedly.")


def generate_text_with_retry(
    client: genai.Client,
    *,
    model: str,
    contents: Any,
    system_instruction: str | None = None,
    temperature: float | None = None,
    top_p: float | None = None,
    thinking_level: str | None = None,
    max_output_tokens: int | None = None,
    stream: bool = False,
    on_chunk: Callable[[str], None] | None = None,
    max_retries: int = 8,
    base_delay: float = 5.0,
    max_delay: float = 60.0,
    jitter: float = 3.0,
    trackers: Sequence[GeminiTokenTracker] | GeminiTokenTracker | None = None,
    label: str = "",
    logger: logging.Logger | None = None,
) -> str:
    """Call Gemini for plain-text output with retry, optional streaming, and token tracking.

    Omits `temperature`, `top_p`, `thinking_config`, and `max_output_tokens` from
    `GenerateContentConfig` whenever they are `None` so deprecated sampling
    parameters are never sent unintentionally.
    """
    log = logger or _DEFAULT_LOGGER
    config_kwargs: dict[str, Any] = {}
    if system_instruction is not None:
        config_kwargs["system_instruction"] = system_instruction
    if temperature is not None:
        config_kwargs["temperature"] = temperature
    if top_p is not None:
        config_kwargs["top_p"] = top_p
    if max_output_tokens is not None:
        config_kwargs["max_output_tokens"] = max_output_tokens
    if thinking_level is not None:
        config_kwargs["thinking_config"] = types.ThinkingConfig(thinking_level=thinking_level)

    config = types.GenerateContentConfig(**config_kwargs) if config_kwargs else None

    if trackers is None:
        tracker_list: list[GeminiTokenTracker] = []
    elif isinstance(trackers, GeminiTokenTracker):
        tracker_list = [trackers]
    else:
        tracker_list = list(trackers)

    attempts = max(1, int(max_retries))
    tag = f"[{label}] " if label else ""

    for attempt in range(1, attempts + 1):
        try:
            log.info("%sQuerying %s (attempt %d/%d)...", tag, model, attempt, attempts)
            if stream and hasattr(client.models, "generate_content_stream"):
                stream_iter = client.models.generate_content_stream(
                    model=model,
                    contents=contents,
                    config=config,
                )
                chunks: list[str] = []
                usage: Any = None
                for chunk in stream_iter:
                    chunk_text = getattr(chunk, "text", None) or ""
                    if chunk_text:
                        chunks.append(chunk_text)
                        if on_chunk is not None:
                            on_chunk(chunk_text)
                    chunk_usage = getattr(chunk, "usage_metadata", None)
                    if chunk_usage is not None:
                        usage = chunk_usage
                full_text = "".join(chunks).strip()
                if not full_text:
                    raise ValueError("Received empty response string from Gemini API.")
                for idx, tracker in enumerate(tracker_list):
                    tracker.record(usage, label, log=(idx == 0))
                return full_text

            response = client.models.generate_content(
                model=model,
                contents=contents,
                config=config,
            )
            if not response.text or not response.text.strip():
                raise ValueError("Received empty response string from Gemini API.")

            usage = getattr(response, "usage_metadata", None)
            for idx, tracker in enumerate(tracker_list):
                tracker.record(usage, label, log=(idx == 0))
            return response.text.strip()
        except KeyboardInterrupt:
            raise
        except Exception as exc:
            if is_fatal_gemini_error(exc):
                log.error("%sFatal Gemini API error (not retrying): %s", tag, exc)
                raise
            if attempt >= attempts:
                log.error("%sExhausted %d retries. Last error: %s", tag, attempts, exc)
                raise

            delay = min(max_delay, (base_delay * (2 ** (attempt - 1))) + random.uniform(0.0, jitter))
            log.warning("%sTransient Gemini error: %s. Retrying in %.1fs...", tag, exc, delay)
            time.sleep(delay)

    raise RuntimeError(f"Gemini text call {label or model} failed unexpectedly.")


def split_balanced_batches(items: Sequence[_T], max_batch_size: int) -> list[list[_T]]:
    """Split a sequence into evenly sized batches, each no larger than `max_batch_size`."""
    if not items:
        return []
    num_batches = max(1, math.ceil(len(items) / max(1, int(max_batch_size))))
    base_size, remainder = divmod(len(items), num_batches)
    batches: list[list[_T]] = []
    start = 0
    for idx in range(num_batches):
        size = base_size + (1 if idx < remainder else 0)
        batches.append(list(items[start : start + size]))
        start += size
    return batches
