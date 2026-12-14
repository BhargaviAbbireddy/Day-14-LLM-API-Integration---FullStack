"""FastAPI backend for Day 14 AI Triage, PII-safe telemetry, and SSE /chat streaming."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from app.logger import TelemetryLogger
from app.schemas import (
    AuditLogEntry,
    ChatRequest,
    TicketRecord,
    TicketSubmitRequest,
    TriageRequest,
    TriageResponse,
)
from llm_clients.pii import mask_pii, mask_ticket_fields
from llm_clients.providers import LLMGateway

ROOT = Path(__file__).resolve().parent.parent
FRONTEND_DIST = ROOT / "frontend" / "dist"
LOG_PATH = ROOT / "logs" / "triage_audit.jsonl"

app = FastAPI(
    title="Day 14 – AI Support Triage & Streaming Assistant",
    version="1.0.0",
    description="FS06 LLM API Integration with structured outputs, SSE streaming, PII masking, and fallback.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:8014",
        "http://127.0.0.1:8014",
    ],
    allow_methods=["*"],
    allow_headers=["*"],
)

gateway = LLMGateway()
telemetry = TelemetryLogger(log_file=LOG_PATH)
TICKETS_DB: list[TicketRecord] = []


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "provider": gateway.resolve_provider()}


@app.post("/api/triage", response_model=TriageResponse)
def suggest_triage(payload: TriageRequest) -> TriageResponse:
    """Mask PII, invoke structured triage with retry & fallback, and log token/latency telemetry."""
    masked_title, masked_desc, pii_counts = mask_ticket_fields(payload.title, payload.description)
    suggestion, usage = gateway.triage_ticket(
        title=masked_title,
        description=masked_desc,
        force_unavailable=payload.simulate_unavailable,
        simulate_malformed_once=payload.simulate_malformed_once,
        simulate_rate_limit_once=payload.simulate_rate_limit_once,
    )
    total_redacted = sum(pii_counts.values())
    telemetry.record_triage(
        usage=usage,
        ai_category=suggestion.category,
        pii_redacted_count=total_redacted,
    )
    return TriageResponse(
        suggestion=suggestion,
        usage=usage,
        pii_redacted=pii_counts,
        masked_preview=f"{masked_title} — {masked_desc}",
    )


@app.post("/api/tickets", response_model=TicketRecord, status_code=201)
def submit_ticket(payload: TicketSubmitRequest) -> TicketRecord:
    """Persist ticket with masked PII and record whether the agent accepted or overrode AI."""
    masked_title, masked_desc, pii_counts = mask_ticket_fields(payload.title, payload.description)
    masked_reply = mask_pii(payload.reply_draft).masked_text
    overridden = bool(
        (payload.ai_suggested_category and payload.ai_suggested_category != payload.category)
        or (payload.ai_suggested_priority and payload.ai_suggested_priority != payload.priority)
    )
    record = TicketRecord(
        id=len(TICKETS_DB) + 1,
        title_masked=masked_title,
        description_masked=masked_desc,
        category=payload.category,
        priority=payload.priority,
        reply_draft=masked_reply,
        ai_suggested_category=payload.ai_suggested_category,
        ai_suggested_priority=payload.ai_suggested_priority,
        human_overridden=overridden,
        override_reason=payload.override_reason if overridden else None,
        created_at=datetime.now(timezone.utc).isoformat(),
    )
    TICKETS_DB.append(record)
    telemetry.record_override(
        ai_category=payload.ai_suggested_category,
        final_category=payload.category,
        overridden=overridden,
        pii_redacted_count=sum(pii_counts.values()),
    )
    return record


@app.get("/api/tickets", response_model=list[TicketRecord])
def list_tickets() -> list[TicketRecord]:
    return list(reversed(TICKETS_DB))


@app.get("/api/logs", response_model=list[AuditLogEntry])
def list_logs() -> list[AuditLogEntry]:
    return telemetry.list_entries()


async def _sse_event_generator(message: str, provider: str | None = None) -> AsyncIterator[str]:
    masked = mask_pii(message).masked_text
    full_chunks: list[str] = []
    try:
        async for chunk in gateway.stream_text_async(masked, provider=provider):
            full_chunks.append(chunk)
            yield f"data: {json.dumps({'token': chunk})}\n\n"
        yield f"data: {json.dumps({'done': True, 'masked_prompt': masked, 'full_text': ''.join(full_chunks).strip()})}\n\n"
    except Exception as exc:
        fallback_msg = (
            "Streaming assistant is temporarily unavailable; please proceed with manual_triage."
        )
        yield f"data: {json.dumps({'error': str(exc), 'token': fallback_msg, 'done': True})}\n\n"


@app.post("/chat")
async def chat_stream_post(payload: ChatRequest) -> StreamingResponse:
    """Expose streaming LLM responses over SSE for React frontend consumption."""
    return StreamingResponse(
        _sse_event_generator(payload.message, payload.provider),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/chat")
async def chat_stream_get(message: str = Query(..., min_length=1, max_length=2000)) -> StreamingResponse:
    """GET variant of /chat SSE stream for EventSource / browser verification."""
    return StreamingResponse(
        _sse_event_generator(message),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


if (FRONTEND_DIST / "assets").exists():
    app.mount("/assets", StaticFiles(directory=str(FRONTEND_DIST / "assets")), name="assets")


@app.get("/")
def serve_frontend():
    index_file = FRONTEND_DIST / "index.html"
    if index_file.exists():
        return FileResponse(str(index_file))
    return JSONResponse(
        {"message": "AI Triage API running. Build frontend with npm run build to serve UI at /."}
    )
