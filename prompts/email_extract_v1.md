# Email Structured Extraction Prompt (Version 1.0)
Version: 1.0.0

Extract structured contact and intent fields from the masked email body:
- `sender_name` (string)
- `company` (string)
- `intent` (one of: `demo_request`, `support_escalation`, `billing_inquiry`, `partnership`, `general_question`)
- `urgency` (one of: `low`, `medium`, `high`)
- `summary` (string, max 160 chars)

Return valid JSON matching the Pydantic `EmailExtraction` schema. Never echo raw email addresses or phone numbers.
