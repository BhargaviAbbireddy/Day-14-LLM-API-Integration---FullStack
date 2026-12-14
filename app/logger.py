"""Structured telemetry and human-override logger guaranteed free of PII."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from app.schemas import AuditLogEntry
from llm_clients.models import LLMUsageMetrics
from llm_clients.pii import has_unmasked_pii, mask_pii


class TelemetryLogger:
    """In-memory and optional JSONL logger that enforces PII-free observability."""

    def __init__(self, log_file: Path | None = None) -> None:
        self._entries: list[AuditLogEntry] = []
        self._log_file = log_file

    def record_triage(
        self,
        *,
        usage: LLMUsageMetrics,
        ai_category: str,
        pii_redacted_count: int,
    ) -> AuditLogEntry:
        entry = AuditLogEntry(
            timestamp=datetime.now(timezone.utc).isoformat(),
            event="ai_triage_suggest",
            provider=usage.provider,
            model=usage.model,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            total_tokens=usage.total_tokens,
            latency_ms=usage.latency_ms,
            retries=usage.retries,
            fallback_used=usage.fallback_used,
            ai_category=ai_category,
            final_category=None,
            overridden=False,
            pii_redacted_count=pii_redacted_count,
        )
        self._append(entry)
        return entry

    def record_override(
        self,
        *,
        ai_category: str | None,
        final_category: str,
        overridden: bool,
        pii_redacted_count: int,
    ) -> AuditLogEntry:
        entry = AuditLogEntry(
            timestamp=datetime.now(timezone.utc).isoformat(),
            event="ticket_submitted_override" if overridden else "ticket_submitted_accepted",
            provider="human_agent",
            model="ui_review",
            input_tokens=0,
            output_tokens=0,
            total_tokens=0,
            latency_ms=0.0,
            retries=0,
            fallback_used=False,
            ai_category=ai_category,
            final_category=final_category,
            overridden=overridden,
            pii_redacted_count=pii_redacted_count,
        )
        self._append(entry)
        return entry

    def _append(self, entry: AuditLogEntry) -> None:
        serialized = entry.model_dump_json()
        if has_unmasked_pii(serialized):
            serialized = mask_pii(serialized).masked_text
            entry = AuditLogEntry.model_validate_json(serialized)
        self._entries.append(entry)
        if self._log_file is not None:
            self._log_file.parent.mkdir(parents=True, exist_ok=True)
            with self._log_file.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry.model_dump()) + "\n")

    def list_entries(self) -> list[AuditLogEntry]:
        return list(reversed(self._entries))

    def clear(self) -> None:
        self._entries.clear()
