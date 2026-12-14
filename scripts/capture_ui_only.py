"""Start Uvicorn locally, capture live React UI screenshots (normal + fallback), and exit cleanly."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.capture_evidence import PY, SHOTS_DIR, capture_live_ui, render_terminal, run_cmd


def main() -> None:
    out1 = SHOTS_DIR / "fig4_ui_triage_workbench.png"
    out2 = SHOTS_DIR / "fig4b_ui_fallback_outage.png"
    ok1 = capture_live_ui(out1, query="?demo=1", port=8014)
    ok2 = capture_live_ui(out2, query="?demo=fallback", port=8015)

    rc_api, out_api = run_cmd([PY, "scripts/demo_api_flows.py"])
    assert rc_api == 0, out_api
    render_terminal(
        "Day 14 | api-sse-flows",
        ["$ .venv\\Scripts\\python.exe scripts/demo_api_flows.py", *out_api.splitlines()],
        SHOTS_DIR / "fig5b_api_sse_flows.png",
        font_size=14,
    )
    print(f"UI normal={ok1} fallback={ok2} api_sse=True")
    if not (ok1 and ok2):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
