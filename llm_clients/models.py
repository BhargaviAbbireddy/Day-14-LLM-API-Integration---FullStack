"""Pydantic v2 models for structured LLM outputs, usage logging, and triage."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

TriageCategory = Literal[
    "access_auth",
    "hardware",
    "software",
    "network",
    "facilities",
    "billing_hr",
    "manual_triage",
]

TriagePriority = Literal["low", "medium", "high", "critical"]


class TicketTriageResult(BaseModel):
    """Schema-validated AI triage payload matching prompts/triage_schema_v1.json."""

    category: TriageCategory
    priority: TriagePriority
    suggested_reply: str = Field(min_length=10, max_length=600)
    confidence: float = Field(ge=0.0, le=1.0)
    reasoning: str = Field(min_length=5, max_length=300)
    fallback_used: bool = False
    prompt_version: str = "1.0.0"


class EmailExtraction(BaseModel):
    """Structured extraction output for the Day 14 email-parsing exercise."""

    sender_name: str = Field(min_length=1, max_length=120)
    company: str = Field(min_length=1, max_length=120)
    intent: Literal[
        "demo_request",
        "support_escalation",
        "billing_inquiry",
        "partnership",
        "general_question",
    ]
    urgency: Literal["low", "medium", "high"]
    summary: str = Field(min_length=5, max_length=160)


class LLMUsageMetrics(BaseModel):
    """Clean observability record containing zero PII."""

    provider: str
    model: str
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    total_tokens: int = Field(ge=0)
    latency_ms: float = Field(ge=0.0)
    retries: int = Field(default=0, ge=0)
    fallback_used: bool = False


class LLMCallResponse(BaseModel):
    """Unified wrapper across OpenAI Responses API, Anthropic Messages API, and local simulator."""

    text: str
    usage: LLMUsageMetrics
    raw_shape_summary: dict[str, str]
