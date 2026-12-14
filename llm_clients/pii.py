"""PII masking helpers executed prior to any external LLM API call or log write."""

from __future__ import annotations

import re
from dataclasses import dataclass

EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
# Matches international and US/IN phone patterns while avoiding short numbers like ticket IDs or ports
PHONE_RE = re.compile(
    r"(?<!\w)(?:\+?\d{1,3}[-.\s]?)?(?:\(?\d{3}\)?[-.\s]?)\d{3}[-.\s]?\d{4}(?!\w)"
)
SECRET_RE = re.compile(r"\b(?:sk-[A-Za-z0-9_-]{12,}|sk-ant-[A-Za-z0-9_-]{12,})\b")


@dataclass(frozen=True)
class PIIReport:
    """Result of masking PII in a text payload."""

    masked_text: str
    emails_redacted: int
    phones_redacted: int
    secrets_redacted: int

    @property
    def total_redacted(self) -> int:
        return self.emails_redacted + self.phones_redacted + self.secrets_redacted


def mask_pii(text: str) -> PIIReport:
    """Redact emails, phone numbers, and accidental API keys from text."""
    if not text:
        return PIIReport(masked_text="", emails_redacted=0, phones_redacted=0, secrets_redacted=0)

    masked, email_count = EMAIL_RE.subn("[EMAIL_REDACTED]", text)
    masked, phone_count = PHONE_RE.subn("[PHONE_REDACTED]", masked)
    masked, secret_count = SECRET_RE.subn("[SECRET_REDACTED]", masked)
    return PIIReport(
        masked_text=masked,
        emails_redacted=email_count,
        phones_redacted=phone_count,
        secrets_redacted=secret_count,
    )


def mask_ticket_fields(title: str, description: str) -> tuple[str, str, dict[str, int]]:
    """Mask title and description and return aggregate redaction counts."""
    t_rep = mask_pii(title)
    d_rep = mask_pii(description)
    counts = {
        "emails_redacted": t_rep.emails_redacted + d_rep.emails_redacted,
        "phones_redacted": t_rep.phones_redacted + d_rep.phones_redacted,
        "secrets_redacted": t_rep.secrets_redacted + d_rep.secrets_redacted,
    }
    return t_rep.masked_text, d_rep.masked_text, counts


def has_unmasked_pii(text: str) -> bool:
    """Return True if raw email, phone, or API key patterns remain in text."""
    return bool(EMAIL_RE.search(text) or PHONE_RE.search(text) or SECRET_RE.search(text))
