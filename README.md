# Day 14 – FS06: LLM API Integration

Production-ready AI Support Triage & SSE Streaming workbench built with FastAPI, Pydantic v2, OpenAI/Anthropic SDK wrappers, React 18 (Vite), PII masking, bounded retries, and graceful `manual_triage` fallback.

## Project Structure

- `prompts/` — Versioned prompt templates (`triage_v1.md`, `email_extract_v1.md`) and JSON schema (`triage_schema_v1.json`)
- `llm_clients/` — Unified `LLMGateway` (Anthropic Messages, OpenAI Responses, deterministic offline simulator), `pii.py` masker, `models.py` Pydantic v2 models, `resilience.py` retry/fallback helpers
- `app/` — FastAPI server (`/api/triage`, `/api/tickets`, `/api/logs`, `/chat` SSE stream, `/health`) and PII-free telemetry logger
- `frontend/` — React 18 + Vite UI (`useChatStream` hook, AI suggest/override workflow, SSE assistant panel)
- `data/tickets_eval_20.json` — 20 synthetic support tickets across 6 categories
- `scripts/` — Practice scripts (`sdk_compare.py`, `extract_emails.py`, `stream_responses.py`, `evaluate_triage.py`, `capture_evidence.py`, `build_day14_docx.py`)
- `tests/test_day14.py` — 11 automated unit & integration tests (`pytest`)
- `screenshots/` — Terminal and live browser UI evidence screenshots
- `Day_14_FS06_LLM_API_Integration_Final.docx` — Final formatted lab submission document

## Setup & Commands

1. Create environment & install Python dependencies:
   ```powershell
   python -m venv .venv
   .venv\Scripts\python.exe -m pip install -r requirements.txt
   ```

2. (Optional) Configure live API keys in `.env` (see `.env.example`). When unset, `LLMGateway` runs in safe deterministic simulator mode.

3. Build React frontend (pre-built under `frontend/dist/`):
   ```powershell
   cd frontend
   npm.cmd install
   npm.cmd run build
   ```

4. Run the FastAPI + React Workbench:
   ```powershell
   .venv\Scripts\python.exe -m uvicorn app.main:app --port 8014
   ```
   Open `http://127.0.0.1:8014/` in your browser.

5. Run practice exercises, 20-ticket evaluation, and tests:
   ```powershell
   .venv\Scripts\python.exe scripts/sdk_compare.py
   .venv\Scripts\python.exe scripts/extract_emails.py
   .venv\Scripts\python.exe scripts/stream_responses.py
   .venv\Scripts\python.exe scripts/evaluate_triage.py
   .venv\Scripts\python.exe -m pytest -q --cov=app --cov=llm_clients --cov-report=term-missing
   ```
