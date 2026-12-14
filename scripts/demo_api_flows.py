"""Exercise live FastAPI endpoints (/api/triage, override, fallback, /api/logs, POST /chat SSE)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.main import TICKETS_DB, app, telemetry
from llm_clients.pii import has_unmasked_pii


def main() -> None:
    TICKETS_DB.clear()
    telemetry.clear()
    client = TestClient(app)

    print("=== 1. POST /api/triage (PII masking + 429 retry) ===")
    r1 = client.post(
        "/api/triage",
        json={
            "title": "Cannot log in after MFA reset (user: priya@acme.test)",
            "description": "Okta push fails; phone +1-415-555-0192. Blocked from portal.",
            "simulate_rate_limit_once": True,
        },
    )
    b1 = r1.json()
    print(f"HTTP {r1.status_code} | category={b1['suggestion']['category']} priority={b1['suggestion']['priority']} conf={b1['suggestion']['confidence']}")
    print(f"Masked preview: {b1['masked_preview']}")
    print(f"Retries={b1['usage']['retries']} | Tokens={b1['usage']['total_tokens']} | Latency={b1['usage']['latency_ms']} ms")

    print("\n=== 2. POST /api/triage (LLM Outage -> manual_triage fallback) ===")
    r2 = client.post(
        "/api/triage",
        json={
            "title": "Laptop screen blank after sleep",
            "description": "Hardware diagnostic needed.",
            "simulate_unavailable": True,
        },
    )
    b2 = r2.json()
    print(f"HTTP {r2.status_code} | category={b2['suggestion']['category']} | fallback_used={b2['suggestion']['fallback_used']}")
    print(f"Reasoning: {b2['suggestion']['reasoning']}")

    print("\n=== 3. POST /api/tickets (Human Override Recorded) ===")
    r3 = client.post(
        "/api/tickets",
        json={
            "title": "Cannot log in after MFA reset (user: priya@acme.test)",
            "description": "Okta push fails; phone +1-415-555-0192.",
            "category": "access_auth",
            "priority": "critical",
            "reply_draft": b1["suggestion"]["suggested_reply"],
            "ai_suggested_category": b1["suggestion"]["category"],
            "ai_suggested_priority": b1["suggestion"]["priority"],
            "ai_confidence": b1["suggestion"]["confidence"],
            "override_reason": "Executive demo blocked; escalated priority from high to critical",
        },
    )
    t3 = r3.json()
    print(f"HTTP {r3.status_code} | Ticket #{t3['id']} | overridden={t3['human_overridden']} | masked_title={t3['title_masked']}")

    print("\n=== 4. POST /chat (SSE Streaming Frames) ===")
    with client.stream("POST", "/chat", json={"message": "Triage guidance for bob@acme.test MFA lock"}) as sse:
        lines = [ln for ln in sse.iter_lines() if ln.startswith("data: ")]
    for ln in lines[:4]:
        print(ln)
    print(f"... ({len(lines)} total SSE frames, last frame below) ...")
    print(lines[-1])

    logs = client.get("/api/logs").json()
    assert not has_unmasked_pii(json.dumps(logs))
    print(f"\n=== 5. GET /api/logs ({len(logs)} entries, unmasked_pii=False) ===")


if __name__ == "__main__":
    main()
