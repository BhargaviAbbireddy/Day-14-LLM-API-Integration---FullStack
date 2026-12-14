"""Day 14 Activity 3: Extract structured EmailExtraction Pydantic records from 5 sample emails."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from llm_clients.pii import has_unmasked_pii, mask_pii
from llm_clients.providers import LLMGateway

SAMPLE_EMAILS = [
    "Hi team, I am Priya Nair from FinEdge Systems. We need an enterprise demo ASAP; call 415-555-0192 or priya@finedge.io.",
    "Hello, production SSO is down for our entire group at Acme Logistics! Urgent escalation needed. Regards, David Chen",
    "Hi billing, we noticed a duplicate invoice charge for CloudGrid Inc. Please review when you can. Thanks, Sarah Kim",
    "Hey there, I am Carlos Mendez at Orbital Labs exploring a reseller partnership next quarter. Reach me at carlos@orbital.dev.",
    "Quick general question from Maya Patel at BrightWave Health: how do I export monthly ticket SLA reports? FYI whenever.",
]


def main() -> None:
    gw = LLMGateway()
    extracted = []
    for idx, raw_email in enumerate(SAMPLE_EMAILS, start=1):
        pii_report = mask_pii(raw_email)
        assert not has_unmasked_pii(pii_report.masked_text)
        record, usage = gw.extract_email(raw_email)
        extracted.append({
            "email_id": idx,
            "pii_redacted": pii_report.total_redacted,
            "data": record.model_dump(),
            "tokens": usage.total_tokens,
        })
    print(json.dumps(extracted, indent=2))


if __name__ == "__main__":
    main()
