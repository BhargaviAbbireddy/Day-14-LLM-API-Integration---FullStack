"""Day 14 Activities 1 & 2: Compare Anthropic Messages API vs OpenAI Responses API & retry demo."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from llm_clients.providers import LLMGateway, compare_sdk_shapes


def main() -> None:
    prompt = "Why should application code load LLM keys from environment variables with timeouts?"
    comparison = compare_sdk_shapes(prompt)
    print("=== Anthropic Messages vs OpenAI Responses Comparison ===")
    print(json.dumps(comparison, indent=2))

    gw = LLMGateway(max_retries=2)
    res = gw.call_text(
        system_prompt="Return a brief security guideline.",
        user_prompt="Contact admin@company.com or 555-234-5678 for key rotation.",
        simulate_transient_failures=1,
    )
    print("\n=== Resilience Demo (429 Retry + PII Masking) ===")
    print(f"Provider: {res.usage.provider} | Retries: {res.usage.retries} | Latency: {res.usage.latency_ms} ms")
    print(f"Tokens: in={res.usage.input_tokens}, out={res.usage.output_tokens}, total={res.usage.total_tokens}")
    print(f"Response: {res.text}")


if __name__ == "__main__":
    main()
