# Project Instructions (Day 14 – FS06 LLM API Integration)

## Stack
- Python 3.14, FastAPI, Uvicorn, Pydantic v2, httpx
- OpenAI Python SDK (`openai`) & Anthropic Python SDK (`anthropic`)
- React 18 (Vite / standalone browser-ready UI) + SSE streaming (`/chat`)
- pytest, pytest-cov

## Commands
- Run tests & coverage: `.venv\Scripts\python.exe -m pytest -q --cov=app --cov=llm_clients --cov-report=term-missing`
- Run 20-ticket evaluation: `.venv\Scripts\python.exe scripts/evaluate_triage.py`
- Run backend server: `.venv\Scripts\python.exe -m uvicorn app.main:app --port 8014`

## Conventions
- Never hardcode API keys; always load from environment variables (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`).
- Always mask PII (emails, phone numbers) before sending text to external LLM APIs or writing logs.
- Version all prompts and JSON schemas under `prompts/`.
- Enforce timeouts, bounded retries (429 / transient 5xx), Pydantic schema validation, and graceful fallback (`manual_triage`).
- Log token counts, latency (ms), model name, and human override decisions cleanly without PII.
