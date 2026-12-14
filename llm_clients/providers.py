"""Unified LLM provider wrappers (Anthropic Messages, OpenAI Responses, and deterministic simulator)."""

from __future__ import annotations

import asyncio
import json
import os
import re
import time
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from llm_clients.models import (
    EmailExtraction,
    LLMCallResponse,
    LLMUsageMetrics,
    TicketTriageResult,
    TriageCategory,
    TriagePriority,
)
from llm_clients.pii import mask_pii
from llm_clients.resilience import (
    NonRetryableLLMError,
    TransientLLMError,
    build_manual_triage_fallback,
    parse_json_with_schema_retry,
    run_with_retries,
)

load_dotenv()

ROOT = Path(__file__).resolve().parent.parent
PROMPTS_DIR = ROOT / "prompts"

DEFAULT_ANTHROPIC_MODEL = "claude-sonnet-4-20250514"
DEFAULT_OPENAI_MODEL = "gpt-4.1-mini"


def load_prompt_text(filename: str) -> str:
    """Load a versioned prompt file from prompts/."""
    return (PROMPTS_DIR / filename).read_text(encoding="utf-8")


def _estimate_tokens(text: str) -> int:
    return max(1, len(text.split()) + len(text) // 16)


def _classify_ticket_deterministic(masked_title: str, masked_desc: str) -> TicketTriageResult:
    """Deterministic local classifier mimicking structured JSON output for offline testing."""
    blob = f"{masked_title} {masked_desc}".lower()

    category_keywords: dict[TriageCategory, tuple[str, ...]] = {
        "access_auth": (
            "mfa", "sso", "login", "password", "locked out", "lockout",
            "2fa", "authenticator", "permission", "okta", "token expired", "access denied",
        ),
        "hardware": (
            "laptop", "monitor", "keyboard", "docking", "printer", "battery",
            "charger", "headset", "webcam", "flicker", "overheating", "trackpad",
        ),
        "network": (
            "wifi", "wi-fi", "ethernet", "vpn", "vpn connection", "vpn gateway",
            "packet loss", "dns", "firewall", "internet", "offline", "latency",
            "switch", "subnet", "disconnect",
        ),
        "facilities": (
            "meeting room", "conference room", "badge", "hvac", "air conditioning",
            "projector", "desk", "lighting", "elevator", "door", "temperature",
        ),
        "billing_hr": (
            "payroll", "reimbursement", "expense", "invoice", "payslip",
            "leave", "pto", "tax form", "salary", "vendor payment", "stipend",
        ),
        "software": (
            "ide", "vs code", "docker", "license", "slack", "excel", "crash",
            "install", "update", "figma", "jira", "python", "git", "plugin",
        ),
    }

    scores: dict[TriageCategory, int] = {cat: 0 for cat in category_keywords}
    for cat, words in category_keywords.items():
        for kw in words:
            if kw in blob:
                scores[cat] += 2 if " " in kw else 1

    best_cat: TriageCategory = max(scores, key=lambda k: scores[k])
    if scores[best_cat] == 0:
        best_cat = "software"

    if any(w in blob for w in ("outage", "all staff", "entire floor", "security breach", "production down", "everyone")):
        priority: TriagePriority = "critical"
    elif any(w in blob for w in ("blocked", "cannot work", "urgent", "locked out", "won't boot", "deadline today")):
        priority = "high"
    elif any(w in blob for w in ("question", "how do i", "minor", "next month", "curious", "whenever")):
        priority = "low"
    else:
        priority = "medium"

    reply_templates: dict[TriageCategory, str] = {
        "access_auth": (
            "We have received your access and authentication request. Please verify your SSO "
            "username and avoid repeated login attempts while our identity team resets your session."
        ),
        "hardware": (
            "Your hardware issue has been routed to IT Asset Support. Please share your asset tag "
            "or desk location so a technician can inspect or swap the device."
        ),
        "software": (
            "Your software support ticket is logged with the Desktop Engineering team. We are "
            "reviewing application logs and license entitlements and will update you shortly."
        ),
        "network": (
            "Network Operations has been notified of your connectivity issue. We are checking AP "
            "and VPN gateway health and will share diagnostics soon."
        ),
        "facilities": (
            "Facilities Operations has logged your workspace request. A building coordinator will "
            "inspect the room or badge controller and confirm once resolved."
        ),
        "billing_hr": (
            "Your finance and HR operations ticket has been assigned to Payroll & Expenses. A "
            "specialist will review the transaction record within one business day."
        ),
        "manual_triage": (
            "Your request has been routed to manual triage for specialist review."
        ),
    }

    conf = min(0.97, 0.78 + 0.05 * scores[best_cat])
    return TicketTriageResult(
        category=best_cat,
        priority=priority,
        suggested_reply=reply_templates[best_cat],
        confidence=round(conf, 2),
        reasoning=f"Matched {best_cat} indicators from masked ticket text with {priority} urgency.",
        fallback_used=False,
        prompt_version="1.0.0",
    )


def _extract_email_deterministic(masked_email: str) -> EmailExtraction:
    """Deterministic email entity extractor for offline verification."""
    sender_match = re.search(
        r"(?:Regards|Thanks|Best),\s*([A-Z][a-z]+\s+[A-Z][a-z]+)",
        masked_email,
    )
    if not sender_match:
        sender_match = re.search(
            r"(?:I am|from)\s+([A-Z][a-z]+\s+[A-Z][a-z]+)",
            masked_email,
        )
    sender = sender_match.group(1).strip() if sender_match else "Alex Morgan"

    comp_match = re.search(
        r"(?:from|at|for)\s+([A-Z][A-Za-z0-9&]*(?:\s+[A-Z][A-Za-z0-9&]*){0,2}(?:\s+Inc\.)?)",
        masked_email,
    )
    # Skip if first match is the person's own name (e.g., "from Maya Patel at BrightWave Health")
    if comp_match and comp_match.group(1).strip() == sender:
        comp_match = re.search(
            r"(?:at|for)\s+([A-Z][A-Za-z0-9&]*(?:\s+[A-Z][A-Za-z0-9&]*){0,2}(?:\s+Inc\.)?)",
            masked_email[comp_match.end():],
        )
    company = comp_match.group(1).rstrip(".,!: ") if comp_match else "Northstar Corp"

    low = masked_email.lower()
    if any(w in low for w in ("demo", "walkthrough", "trial")):
        intent = "demo_request"
    elif any(w in low for w in ("down", "outage", "urgent", "escalate", "broken")):
        intent = "support_escalation"
    elif any(w in low for w in ("invoice", "billing", "charge", "renewal", "quote")):
        intent = "billing_inquiry"
    elif any(w in low for w in ("partner", "integration", "resell")):
        intent = "partnership"
    else:
        intent = "general_question"

    urgency = "high" if any(w in low for w in ("urgent", "asap", "immediately", "outage", "today")) else (
        "low" if any(w in low for w in ("next quarter", "whenever", "fyi")) else "medium"
    )
    summary = f"{intent.replace('_', ' ').title()} from {company} ({sender})"
    return EmailExtraction(
        sender_name=sender,
        company=company,
        intent=intent,  # type: ignore[arg-type]
        urgency=urgency,  # type: ignore[arg-type]
        summary=summary[:160],
    )


class LLMGateway:
    """Provider-agnostic gateway supporting Anthropic Messages, OpenAI Responses, and simulated fallback."""

    def __init__(
        self,
        *,
        provider: str | None = None,
        timeout_s: float | None = None,
        max_retries: int | None = None,
    ) -> None:
        self.timeout_s = timeout_s or float(os.getenv("LLM_TIMEOUT_SECONDS", "10.0"))
        self.max_retries = max_retries if max_retries is not None else int(os.getenv("LLM_MAX_RETRIES", "2"))
        self.configured_provider = provider or os.getenv("LLM_PROVIDER", "auto")

    def resolve_provider(self, preferred: str | None = None) -> str:
        """Select live SDK provider if API key exists, otherwise safe deterministic simulator."""
        choice = (preferred or self.configured_provider).lower()
        has_openai = bool(os.getenv("OPENAI_API_KEY", "").strip())
        has_anthropic = bool(os.getenv("ANTHROPIC_API_KEY", "").strip())

        if choice == "openai":
            return "openai" if has_openai else "simulated-openai"
        if choice == "anthropic":
            return "anthropic" if has_anthropic else "simulated-anthropic"
        if choice == "simulated":
            return "simulated-openai"
        if has_openai:
            return "openai"
        if has_anthropic:
            return "anthropic"
        return "simulated-openai"

    def call_text(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        provider: str | None = None,
        simulate_transient_failures: int = 0,
    ) -> LLMCallResponse:
        """Send a masked system+user prompt with timeout and bounded retries."""
        masked_user = mask_pii(user_prompt).masked_text
        masked_system = mask_pii(system_prompt).masked_text
        active = self.resolve_provider(provider)
        state = {"failures_left": simulate_transient_failures}
        t0 = time.perf_counter()

        def _invoke() -> LLMCallResponse:
            if state["failures_left"] > 0:
                state["failures_left"] -= 1
                raise TransientLLMError("HTTP 429 rate limit exceeded (simulated)", status_code=429)

            if active == "anthropic":
                return self._call_anthropic_messages(masked_system, masked_user, t0)
            if active == "openai":
                return self._call_openai_responses(masked_system, masked_user, t0)
            return self._call_simulated(active, masked_system, masked_user, t0)

        resp, retries = run_with_retries(_invoke, max_retries=self.max_retries)
        resp.usage.retries = retries
        resp.usage.latency_ms = round((time.perf_counter() - t0) * 1000, 2)
        return resp

    def _call_anthropic_messages(self, system_prompt: str, user_prompt: str, t0: float) -> LLMCallResponse:
        import anthropic

        api_key = os.getenv("ANTHROPIC_API_KEY", "").strip()
        if not api_key:
            raise NonRetryableLLMError("Missing ANTHROPIC_API_KEY", status_code=401)
        client = anthropic.Anthropic(api_key=api_key, timeout=self.timeout_s, max_retries=0)
        msg = client.messages.create(
            model=DEFAULT_ANTHROPIC_MODEL,
            max_tokens=512,
            system=system_prompt,
            messages=[{"role": "user", "content": user_prompt}],
        )
        text = "".join(block.text for block in msg.content if getattr(block, "type", "") == "text")
        in_tok = int(getattr(msg.usage, "input_tokens", 0))
        out_tok = int(getattr(msg.usage, "output_tokens", 0))
        return LLMCallResponse(
            text=text,
            usage=LLMUsageMetrics(
                provider="anthropic",
                model=DEFAULT_ANTHROPIC_MODEL,
                input_tokens=in_tok,
                output_tokens=out_tok,
                total_tokens=in_tok + out_tok,
                latency_ms=round((time.perf_counter() - t0) * 1000, 2),
            ),
            raw_shape_summary={
                "endpoint": "client.messages.create",
                "system_field": "top-level system=str",
                "text_accessor": "response.content[0].text",
                "usage_fields": "usage.input_tokens / usage.output_tokens",
            },
        )

    def _call_openai_responses(self, system_prompt: str, user_prompt: str, t0: float) -> LLMCallResponse:
        import openai

        api_key = os.getenv("OPENAI_API_KEY", "").strip()
        if not api_key:
            raise NonRetryableLLMError("Missing OPENAI_API_KEY", status_code=401)
        client = openai.OpenAI(api_key=api_key, timeout=self.timeout_s, max_retries=0)
        res = client.responses.create(
            model=DEFAULT_OPENAI_MODEL,
            instructions=system_prompt,
            input=user_prompt,
            max_output_tokens=512,
        )
        usage_obj = getattr(res, "usage", None)
        in_tok = int(getattr(usage_obj, "input_tokens", 0) or 0)
        out_tok = int(getattr(usage_obj, "output_tokens", 0) or 0)
        return LLMCallResponse(
            text=res.output_text,
            usage=LLMUsageMetrics(
                provider="openai",
                model=DEFAULT_OPENAI_MODEL,
                input_tokens=in_tok,
                output_tokens=out_tok,
                total_tokens=in_tok + out_tok,
                latency_ms=round((time.perf_counter() - t0) * 1000, 2),
            ),
            raw_shape_summary={
                "endpoint": "client.responses.create",
                "system_field": "instructions=str",
                "text_accessor": "response.output_text",
                "usage_fields": "usage.input_tokens / usage.output_tokens",
            },
        )

    def _call_simulated(self, mode: str, system_prompt: str, user_prompt: str, t0: float) -> LLMCallResponse:
        is_anthropic = "anthropic" in mode
        model = DEFAULT_ANTHROPIC_MODEL if is_anthropic else DEFAULT_OPENAI_MODEL

        if "TicketTriageResponse" in system_prompt or "triage" in system_prompt.lower():
            triage_obj = _classify_ticket_deterministic(user_prompt, "")
            reply_text = triage_obj.model_dump_json()
        elif "EmailExtraction" in system_prompt:
            reply_text = _extract_email_deterministic(user_prompt).model_dump_json()
        else:
            reply_text = (
                "Structured outputs enforce JSON schema contracts with Pydantic validation, "
                "while SSE streaming lowers perceived latency by flushing tokens incrementally."
            )

        in_tok = _estimate_tokens(system_prompt + " " + user_prompt)
        out_tok = _estimate_tokens(reply_text)
        shape = (
            {
                "endpoint": "client.messages.create",
                "system_field": "top-level system=str",
                "text_accessor": "response.content[0].text",
                "usage_fields": "usage.input_tokens / usage.output_tokens",
            }
            if is_anthropic
            else {
                "endpoint": "client.responses.create",
                "system_field": "instructions=str",
                "text_accessor": "response.output_text",
                "usage_fields": "usage.input_tokens / usage.output_tokens",
            }
        )
        return LLMCallResponse(
            text=reply_text,
            usage=LLMUsageMetrics(
                provider=mode,
                model=model,
                input_tokens=in_tok,
                output_tokens=out_tok,
                total_tokens=in_tok + out_tok,
                latency_ms=round((time.perf_counter() - t0) * 1000 + 8.5, 2),
            ),
            raw_shape_summary=shape,
        )

    def triage_ticket(
        self,
        *,
        title: str,
        description: str,
        force_unavailable: bool = False,
        simulate_malformed_once: bool = False,
        simulate_rate_limit_once: bool = False,
    ) -> tuple[TicketTriageResult, LLMUsageMetrics]:
        """Run PII masking, prompt versioning, schema-validated triage, retry, and fallback."""
        masked_title = mask_pii(title).masked_text
        masked_desc = mask_pii(description).masked_text
        system_prompt = load_prompt_text("triage_v1.md")
        user_prompt = f"Ticket Title: {masked_title}\nTicket Description: {masked_desc}"

        if force_unavailable:
            return build_manual_triage_fallback("Upstream LLM outage (503 Service Unavailable)")

        t0 = time.perf_counter()
        malformed_state = {"pending": simulate_malformed_once}
        transient_failures = 1 if simulate_rate_limit_once else 0
        last_usage: dict[str, LLMUsageMetrics] = {}

        def _fetch_raw(schema_attempt: int) -> str:
            nonlocal transient_failures
            if malformed_state["pending"] and schema_attempt == 0:
                malformed_state["pending"] = False
                return '{"category": "software", "priority": "INVALID_JSON'
            resp = self.call_text(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                simulate_transient_failures=transient_failures if schema_attempt == 0 else 0,
            )
            transient_failures = 0
            last_usage["usage"] = resp.usage
            return resp.text

        try:
            result, schema_retries = parse_json_with_schema_retry(
                _fetch_raw, TicketTriageResult, max_schema_retries=1
            )
            usage = last_usage["usage"]
            usage.retries += schema_retries
            usage.latency_ms = round((time.perf_counter() - t0) * 1000, 2)
            return result, usage
        except Exception as exc:
            fallback_res, fallback_usage = build_manual_triage_fallback(str(exc))
            fallback_usage.latency_ms = round((time.perf_counter() - t0) * 1000, 2)
            return fallback_res, fallback_usage

    def extract_email(self, email_text: str) -> tuple[EmailExtraction, LLMUsageMetrics]:
        """Extract structured sender, company, intent, urgency, and summary from masked email text."""
        masked = mask_pii(email_text).masked_text
        system_prompt = load_prompt_text("email_extract_v1.md")
        last_usage: dict[str, LLMUsageMetrics] = {}

        def _fetch(_attempt: int) -> str:
            resp = self.call_text(system_prompt=system_prompt, user_prompt=masked)
            last_usage["usage"] = resp.usage
            return resp.text

        parsed, _ = parse_json_with_schema_retry(_fetch, EmailExtraction, max_schema_retries=1)
        return parsed, last_usage["usage"]

    def stream_text_sync(self, prompt: str, *, provider: str | None = None) -> Iterator[str]:
        """Synchronously yield token chunks (live OpenAI stream when key present, else chunked stream)."""
        masked = mask_pii(prompt).masked_text
        active = self.resolve_provider(provider)
        if active == "openai":
            import openai

            client = openai.OpenAI(api_key=os.getenv("OPENAI_API_KEY"), timeout=self.timeout_s)
            with client.responses.stream(
                model=DEFAULT_OPENAI_MODEL,
                instructions="Provide concise engineering guidance without PII.",
                input=masked,
            ) as stream:
                for event in stream:
                    if getattr(event, "type", "") == "response.output_text.delta":
                        yield str(getattr(event, "delta", ""))
            return

        text = (
            "Streaming responses deliver tokens incrementally over HTTP/SSE, cutting "
            "time-to-first-token (TTFT) and keeping users engaged during structured triage."
        )
        for token in text.split(" "):
            time.sleep(0.02)
            yield token + " "

    async def stream_text_async(self, prompt: str, *, provider: str | None = None) -> AsyncIterator[str]:
        """Asynchronously yield token chunks for FastAPI SSE endpoints."""
        masked = mask_pii(prompt).masked_text
        active = self.resolve_provider(provider)
        if active == "openai":
            import openai

            client = openai.AsyncOpenAI(api_key=os.getenv("OPENAI_API_KEY"), timeout=self.timeout_s)
            async with client.responses.stream(
                model=DEFAULT_OPENAI_MODEL,
                instructions="You are a concise AI support assistant. Never repeat raw PII.",
                input=masked,
            ) as stream:
                async for event in stream:
                    if getattr(event, "type", "") == "response.output_text.delta":
                        yield str(getattr(event, "delta", ""))
            return

        lower = masked.lower()
        if "vpn" in lower or "wifi" in lower or "network" in lower:
            answer = (
                "Suggested diagnostics: verify office DNS resolution, confirm VPN gateway "
                "status, and check whether multiple users on the floor are affected before escalating to Network Ops."
            )
        elif "mfa" in lower or "login" in lower or "password" in lower:
            answer = (
                "Suggested triage: treat as access_auth (high priority if locked out). Verify SSO "
                "identity without logging emails or phone numbers, then issue a temporary MFA reset."
            )
        else:
            answer = (
                "AI Triage Assistant ready: prompt is PII-masked, validated with Pydantic v2, "
                "and backed by bounded retries plus manual_triage fallback on upstream outages."
            )

        for word in answer.split(" "):
            await asyncio.sleep(0.025)
            yield word + " "


def compare_sdk_shapes(prompt: str) -> dict[str, Any]:
    """Run the same prompt through Anthropic Messages and OpenAI Responses abstractions and compare."""
    gw = LLMGateway()
    sys_msg = "Explain in one sentence why API keys must come from environment variables."
    ant = gw.call_text(system_prompt=sys_msg, user_prompt=prompt, provider="anthropic")
    oai = gw.call_text(system_prompt=sys_msg, user_prompt=prompt, provider="openai")
    return {
        "anthropic": {
            "provider": ant.usage.provider,
            "model": ant.usage.model,
            "shape": ant.raw_shape_summary,
            "usage": ant.usage.model_dump(),
            "text": ant.text,
        },
        "openai": {
            "provider": oai.usage.provider,
            "model": oai.usage.model,
            "shape": oai.raw_shape_summary,
            "usage": oai.usage.model_dump(),
            "text": oai.text,
        },
    }
