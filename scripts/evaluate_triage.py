"""Evaluate AI Triage across 20 synthetic tickets for schema validity, accuracy, PII masking, tokens, and latency."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from llm_clients.pii import has_unmasked_pii, mask_ticket_fields
from llm_clients.providers import LLMGateway

EVAL_DATA = ROOT / "data" / "tickets_eval_20.json"
OUT_JSON = ROOT / "logs" / "eval_report_20.json"


def run_evaluation() -> dict:
    tickets = json.loads(EVAL_DATA.read_text(encoding="utf-8"))
    gw = LLMGateway()
    rows = []
    valid_schema_count = 0
    category_correct = 0
    priority_correct = 0
    total_tokens = 0
    total_latency_ms = 0.0
    total_pii_masked = 0
    pii_leaked = 0

    for item in tickets:
        m_title, m_desc, counts = mask_ticket_fields(item["title"], item["description"])
        if has_unmasked_pii(m_title) or has_unmasked_pii(m_desc):
            pii_leaked += 1
        redacted = sum(counts.values())
        total_pii_masked += redacted

        result, usage = gw.triage_ticket(title=m_title, description=m_desc)
        schema_ok = not result.fallback_used and result.category != "manual_triage"
        if schema_ok:
            valid_schema_count += 1
        cat_ok = result.category == item["expected_category"]
        pri_ok = result.priority == item["expected_priority"]
        if cat_ok:
            category_correct += 1
        if pri_ok:
            priority_correct += 1

        total_tokens += usage.total_tokens
        total_latency_ms += usage.latency_ms
        rows.append({
            "id": item["id"],
            "expected_category": item["expected_category"],
            "predicted_category": result.category,
            "category_match": cat_ok,
            "expected_priority": item["expected_priority"],
            "predicted_priority": result.priority,
            "priority_match": pri_ok,
            "confidence": result.confidence,
            "tokens": usage.total_tokens,
            "latency_ms": usage.latency_ms,
            "pii_redacted": redacted,
        })

    # Verify graceful fallback and retry resilience explicitly
    fallback_res, fallback_usage = gw.triage_ticket(
        title="Outage test",
        description="Simulating LLM API unavailable.",
        force_unavailable=True,
    )
    malformed_res, malformed_usage = gw.triage_ticket(
        title="Printer jam on floor 2",
        description="Office printer needs service.",
        simulate_malformed_once=True,
    )

    n = len(tickets)
    summary = {
        "total_tickets": n,
        "provider": gw.resolve_provider(),
        "schema_valid_rate_pct": round(100.0 * valid_schema_count / n, 1),
        "category_accuracy_pct": round(100.0 * category_correct / n, 1),
        "priority_accuracy_pct": round(100.0 * priority_correct / n, 1),
        "total_tokens": total_tokens,
        "avg_tokens_per_ticket": round(total_tokens / n, 1),
        "avg_latency_ms": round(total_latency_ms / n, 2),
        "total_pii_redacted": total_pii_masked,
        "pii_leaked_count": pii_leaked,
        "outage_fallback_category": fallback_res.category,
        "outage_fallback_used": fallback_usage.fallback_used,
        "malformed_json_recovered": (not malformed_res.fallback_used and malformed_usage.retries >= 1),
        "malformed_retry_count": malformed_usage.retries,
        "rows": rows,
    }
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


def main() -> None:
    summary = run_evaluation()
    print(f"20-Ticket Evaluation Summary ({summary['provider']})")
    print(f"  Schema Validity : {summary['schema_valid_rate_pct']}% (target >= 95%)")
    print(f"  Category Accuracy: {summary['category_accuracy_pct']}% (target >= 80%)")
    print(f"  Priority Accuracy: {summary['priority_accuracy_pct']}%")
    print(f"  Avg Latency / Tkt: {summary['avg_latency_ms']} ms")
    print(f"  Total / Avg Toks : {summary['total_tokens']} / {summary['avg_tokens_per_ticket']}")
    print(f"  PII Masked / Leak: {summary['total_pii_redacted']} / {summary['pii_leaked_count']}")
    print(f"  Outage Fallback  : {summary['outage_fallback_category']} (used={summary['outage_fallback_used']})")
    print(f"  Malformed Retry  : recovered={summary['malformed_json_recovered']} (retries={summary['malformed_retry_count']})")


if __name__ == "__main__":
    main()
