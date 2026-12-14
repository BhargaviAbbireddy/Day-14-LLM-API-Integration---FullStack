"""Pydantic v2 API request/response schemas for AI Triage and SSE Chat."""

from __future__ import annotations

from pydantic import BaseModel, Field

from llm_clients.models import (
    LLMUsageMetrics,
    TicketTriageResult,
    TriageCategory,
    TriagePriority,
)


class TriageRequest(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    description: str = Field(min_length=5, max_length=4000)
    simulate_unavailable: bool = False
    simulate_malformed_once: bool = False
    simulate_rate_limit_once: bool = False


class TriageResponse(BaseModel):
    suggestion: TicketTriageResult
    usage: LLMUsageMetrics
    pii_redacted: dict[str, int]
    masked_preview: str


class TicketSubmitRequest(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    description: str = Field(min_length=5, max_length=4000)
    category: TriageCategory
    priority: TriagePriority
    reply_draft: str = Field(min_length=5, max_length=1000)
    ai_suggested_category: TriageCategory | None = None
    ai_suggested_priority: TriagePriority | None = None
    ai_confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    override_reason: str | None = Field(default=None, max_length=240)


class TicketRecord(BaseModel):
    id: int
    title_masked: str
    description_masked: str
    category: TriageCategory
    priority: TriagePriority
    reply_draft: str
    ai_suggested_category: TriageCategory | None = None
    ai_suggested_priority: TriagePriority | None = None
    human_overridden: bool
    override_reason: str | None = None
    created_at: str


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    provider: str | None = None


class AuditLogEntry(BaseModel):
    timestamp: str
    event: str
    provider: str
    model: str
    input_tokens: int
    output_tokens: int
    total_tokens: int
    latency_ms: float
    retries: int
    fallback_used: bool
    ai_category: str | None = None
    final_category: str | None = None
    overridden: bool = False
    pii_redacted_count: int = 0
