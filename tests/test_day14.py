"""Comprehensive pytest suite for Day 14 (FS06 LLM API Integration)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.main import TICKETS_DB, app, telemetry
from llm_clients.models import TicketTriageResult
from llm_clients.pii import has_unmasked_pii, mask_pii, mask_ticket_fields
from llm_clients.providers import LLMGateway, compare_sdk_shapes
from llm_clients.resilience import NonRetryableLLMError, TransientLLMError, run_with_retries
from scripts.evaluate_triage import run_evaluation

client = TestClient(app)


def setup_function() -> None:
    TICKETS_DB.clear()
    telemetry.clear()


def test_pii_masking_emails_phones_and_secrets() -> None:
    raw = "Reach me at alice.smith@acme.com or +1-415-555-0199 with key sk-abcdef1234567890."
    report = mask_pii(raw)
    assert report.emails_redacted == 1
    assert report.phones_redacted == 1
    assert report.secrets_redacted == 1
    assert "[EMAIL_REDACTED]" in report.masked_text
    assert "[PHONE_REDACTED]" in report.masked_text
    assert "[SECRET_REDACTED]" in report.masked_text
    assert not has_unmasked_pii(report.masked_text)


def test_mask_ticket_fields_aggregates_counts() -> None:
    t, d, counts = mask_ticket_fields(
        "Help user bob@corp.io",
        "Call 212-555-0140 or email backup@corp.io",
    )
    assert counts["emails_redacted"] == 2
    assert counts["phones_redacted"] == 1
    assert not has_unmasked_pii(t)
    assert not has_unmasked_pii(d)


def test_sdk_comparison_and_env_key_policy() -> None:
    comp = compare_sdk_shapes("Check timeout handling.")
    assert comp["anthropic"]["shape"]["endpoint"] == "client.messages.create"
    assert comp["openai"]["shape"]["endpoint"] == "client.responses.create"
    assert comp["anthropic"]["usage"]["total_tokens"] > 0
    assert comp["openai"]["usage"]["total_tokens"] > 0


def test_retries_on_429_and_fails_fast_on_401() -> None:
    attempts = {"count": 0}

    def flaky() -> str:
        attempts["count"] += 1
        if attempts["count"] < 2:
            raise TransientLLMError("429 Too Many Requests", status_code=429)
        return "ok"

    val, retries = run_with_retries(flaky, max_retries=2, base_delay_s=0.001)
    assert val == "ok"
    assert retries == 1

    def auth_err() -> str:
        raise NonRetryableLLMError("401 Unauthorized", status_code=401)

    try:
        run_with_retries(auth_err, max_retries=2, base_delay_s=0.001)
        assert False, "Expected NonRetryableLLMError"
    except NonRetryableLLMError:
        pass


def test_triage_schema_validation_malformed_retry_and_outage_fallback() -> None:
    gw = LLMGateway()
    ok_res, ok_usage = gw.triage_ticket(
        title="Okta MFA token expired",
        description="Locked out of SSO login portal.",
        simulate_malformed_once=True,
    )
    assert ok_res.category == "access_auth"
    assert ok_usage.retries >= 1
    assert not ok_res.fallback_used

    fb_res, fb_usage = gw.triage_ticket(
        title="Any issue",
        description="Server down test",
        force_unavailable=True,
    )
    assert fb_res.category == "manual_triage"
    assert fb_res.fallback_used is True
    assert fb_usage.fallback_used is True


def test_email_extraction_structured_output() -> None:
    gw = LLMGateway()
    rec, usage = gw.extract_email(
        "Hi team, I am Priya Nair from FinEdge Systems. Need demo ASAP at priya@finedge.io or 415-555-0192."
    )
    assert rec.sender_name == "Priya Nair"
    assert rec.company == "FinEdge Systems"
    assert rec.intent == "demo_request"
    assert rec.urgency == "high"
    assert not has_unmasked_pii(rec.summary)
    assert usage.total_tokens > 0


def test_fastapi_triage_override_logs_and_sse_chat() -> None:
    triage_resp = client.post(
        "/api/triage",
        json={
            "title": "VPN drops for john@corp.test",
            "description": "Call 415-555-0199 when VPN gateway times out.",
            "simulate_rate_limit_once": True,
        },
    )
    assert triage_resp.status_code == 200
    body = triage_resp.json()
    assert body["suggestion"]["category"] == "network"
    assert body["pii_redacted"]["emails_redacted"] == 1
    assert body["pii_redacted"]["phones_redacted"] == 1
    assert body["usage"]["retries"] == 1
    assert not has_unmasked_pii(body["masked_preview"])

    # Human agent overrides category and submits ticket
    submit_resp = client.post(
        "/api/tickets",
        json={
            "title": "VPN drops for john@corp.test",
            "description": "Call 415-555-0199 when VPN gateway times out.",
            "category": "software",
            "priority": "high",
            "reply_draft": body["suggestion"]["suggested_reply"],
            "ai_suggested_category": body["suggestion"]["category"],
            "ai_suggested_priority": body["suggestion"]["priority"],
            "ai_confidence": body["suggestion"]["confidence"],
            "override_reason": "Root cause is VPN client binary crash",
        },
    )
    assert submit_resp.status_code == 201
    ticket = submit_resp.json()
    assert ticket["human_overridden"] is True
    assert not has_unmasked_pii(ticket["title_masked"])
    assert not has_unmasked_pii(ticket["description_masked"])

    logs_resp = client.get("/api/logs")
    assert logs_resp.status_code == 200
    logs = logs_resp.json()
    assert len(logs) == 2
    assert not has_unmasked_pii(json.dumps(logs))

    # SSE /chat streaming check
    with client.stream("POST", "/chat", json={"message": "Explain VPN triage for bob@example.com"}) as sse:
        assert sse.status_code == 200
        raw_stream = "".join(sse.iter_text())
    assert "data: " in raw_stream
    assert '"done": true' in raw_stream
    assert "bob@example.com" not in raw_stream
    assert "[EMAIL_REDACTED]" in raw_stream


def test_fastapi_outage_fallback_endpoint() -> None:
    resp = client.post(
        "/api/triage",
        json={
            "title": "Laptop won't boot",
            "description": "Black screen on startup.",
            "simulate_unavailable": True,
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["suggestion"]["category"] == "manual_triage"
    assert data["suggestion"]["fallback_used"] is True
    TicketTriageResult.model_validate(data["suggestion"])


def test_twenty_ticket_evaluation_meets_rubric() -> None:
    summary = run_evaluation()
    assert summary["total_tickets"] == 20
    assert summary["schema_valid_rate_pct"] >= 95.0
    assert summary["category_accuracy_pct"] >= 80.0
    assert summary["pii_leaked_count"] == 0
    assert summary["outage_fallback_category"] == "manual_triage"
    assert summary["malformed_json_recovered"] is True


def test_health_frontend_and_get_chat_sse() -> None:
    h = client.get("/health")
    assert h.status_code == 200
    assert h.json()["status"] == "ok"

    ui = client.get("/")
    assert ui.status_code == 200
    assert "text/html" in ui.headers["content-type"]

    with client.stream("GET", "/chat?message=Check%20MFA%20reset") as sse:
        assert sse.status_code == 200
        body = "".join(sse.iter_text())
    assert "access_auth" in body
    assert '"done": true' in body

    tickets_res = client.get("/api/tickets")
    assert tickets_res.status_code == 200
    assert tickets_res.json() == []


def test_live_sdk_wrappers_with_mocked_clients(monkeypatch) -> None:
    import types

    class FakeTextBlock:
        type = "text"
        text = "Anthropic live mock reply"

    class FakeAntUsage:
        input_tokens = 12
        output_tokens = 8

    class FakeAntMsg:
        content = [FakeTextBlock()]
        usage = FakeAntUsage()

    class FakeAntClient:
        def __init__(self, **kwargs):
            self.messages = types.SimpleNamespace(create=lambda **kw: FakeAntMsg())

    class FakeOaiUsage:
        input_tokens = 14
        output_tokens = 9

    class FakeOaiResp:
        output_text = "OpenAI live mock reply"
        usage = FakeOaiUsage()

    class FakeOaiClient:
        def __init__(self, **kwargs):
            self.responses = types.SimpleNamespace(create=lambda **kw: FakeOaiResp())

    import anthropic
    import openai

    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-ant-key")
    monkeypatch.setenv("OPENAI_API_KEY", "test-oai-key")
    monkeypatch.setattr(anthropic, "Anthropic", FakeAntClient)
    monkeypatch.setattr(openai, "OpenAI", FakeOaiClient)

    gw = LLMGateway()
    ant_resp = gw.call_text(system_prompt="sys", user_prompt="hello", provider="anthropic")
    assert ant_resp.text == "Anthropic live mock reply"
    assert ant_resp.usage.total_tokens == 20

    oai_resp = gw.call_text(system_prompt="sys", user_prompt="hello", provider="openai")
    assert oai_resp.text == "OpenAI live mock reply"
    assert oai_resp.usage.total_tokens == 23

