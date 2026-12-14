"""Timeout, bounded retry (429 / transient 5xx / timeout), and manual_triage fallback."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import TypeVar

from pydantic import ValidationError

from llm_clients.models import LLMUsageMetrics, TicketTriageResult

T = TypeVar("T")


class TransientLLMError(Exception):
    """Raised on retryable upstream failures such as HTTP 429, 503, or timeout."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class NonRetryableLLMError(Exception):
    """Raised on permanent failures such as HTTP 401 or invalid request configuration."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


def is_retryable_exception(exc: Exception) -> bool:
    """Detect whether an SDK or HTTP exception represents a transient failure."""
    if isinstance(exc, (TransientLLMError, TimeoutError)):
        return True
    status_code = getattr(exc, "status_code", None)
    if status_code in {408, 409, 429, 500, 502, 503, 504}:
        return True
    name = type(exc).__name__.lower()
    return any(tok in name for tok in ("ratelimit", "timeout", "apiconnection", "internalserver"))


def run_with_retries(
    fn: Callable[[], T],
    *,
    max_retries: int = 2,
    base_delay_s: float = 0.05,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> tuple[T, int]:
    """Execute `fn` with bounded exponential backoff retries on transient errors."""
    attempts = 0
    while True:
        try:
            return fn(), attempts
        except Exception as exc:
            if attempts >= max_retries or not is_retryable_exception(exc):
                raise
            delay = base_delay_s * (2**attempts)
            attempts += 1
            sleep_fn(delay)


def parse_json_with_schema_retry(
    raw_fetcher: Callable[[int], str],
    model_cls: type[T],
    *,
    max_schema_retries: int = 1,
) -> tuple[T, int]:
    """Validate raw JSON text against a Pydantic model, retrying once on malformed JSON."""
    attempts = 0
    while True:
        raw_text = raw_fetcher(attempts)
        cleaned = raw_text.strip()
        if cleaned.startswith("```"):
            lines = [ln for ln in cleaned.splitlines() if not ln.strip().startswith("```")]
            cleaned = "\n".join(lines).strip()
        try:
            parsed = model_cls.model_validate_json(cleaned)  # type: ignore[attr-defined]
            return parsed, attempts
        except (ValidationError, ValueError) as exc:
            if attempts >= max_schema_retries:
                raise TransientLLMError(f"Schema validation failed after retry: {exc}") from exc
            attempts += 1


def build_manual_triage_fallback(reason: str, prompt_version: str = "1.0.0") -> tuple[TicketTriageResult, LLMUsageMetrics]:
    """Return a deterministic manual_triage response when the LLM is unavailable or invalid."""
    result = TicketTriageResult(
        category="manual_triage",
        priority="medium",
        suggested_reply=(
            "Thank you for contacting IT Support. Your request has been queued for manual "
            "specialist review and a support engineer will follow up shortly."
        ),
        confidence=0.0,
        reasoning=f"Graceful fallback triggered: {reason[:220]}",
        fallback_used=True,
        prompt_version=prompt_version,
    )
    usage = LLMUsageMetrics(
        provider="fallback",
        model="manual_triage",
        input_tokens=0,
        output_tokens=0,
        total_tokens=0,
        latency_ms=0.0,
        retries=0,
        fallback_used=True,
    )
    return result, usage
