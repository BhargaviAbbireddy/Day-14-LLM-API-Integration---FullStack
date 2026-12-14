"""Execute Day 14 verification commands, capture live UI screenshot, and render terminal PNGs."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import time
from pathlib import Path

import httpx
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
PY = str(ROOT / ".venv" / "Scripts" / "python.exe")
SHOTS_DIR = ROOT / "screenshots"

FONT_PATH = Path(r"C:\Windows\Fonts\consola.ttf")
CHROME_CANDIDATES = [
    Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
    Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
]


def run_cmd(args: list[str]) -> tuple[int, str]:
    proc = subprocess.run(
        args,
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    out = proc.stdout.strip()
    if proc.stderr.strip():
        err = proc.stderr.strip()
        out = f"{out}\n{err}".strip()
    return proc.returncode, out


def render_terminal(
    title: str,
    lines: list[str],
    out_path: Path,
    width: int = 1040,
    font_size: int = 15,
) -> None:
    font = ImageFont.truetype(str(FONT_PATH), font_size) if FONT_PATH.exists() else ImageFont.load_default()
    hdr_font = ImageFont.truetype(str(FONT_PATH), 15) if FONT_PATH.exists() else font

    pad_x = 18
    pad_y = 14
    header_h = 34
    line_h = int(font_size * 1.38)
    wrapped: list[str] = []
    max_chars = 108
    for raw_line in lines:
        raw_line = raw_line.expandtabs(4)
        if len(raw_line) <= max_chars:
            wrapped.append(raw_line)
        else:
            current = raw_line
            while len(current) > max_chars:
                wrapped.append(current[:max_chars])
                current = "  " + current[max_chars:]
            wrapped.append(current)

    height = header_h + pad_y * 2 + max(len(wrapped), 1) * line_h + 26
    img = Image.new("RGB", (width, height), (15, 23, 42))  # #0F172A
    draw = ImageDraw.Draw(img)

    draw.rectangle([0, 0, width, header_h], fill=(30, 41, 59))  # #1E293B
    draw.text((14, 8), title, fill=(203, 213, 225), font=hdr_font)

    y = header_h + pad_y
    for line in wrapped:
        color = (226, 232, 240)
        if line.startswith("$ ") or line.startswith("> "):
            color = (147, 197, 253)
        elif "error" in line.lower() or "leaked" in line.lower() and not line.strip().endswith("0"):
            color = (252, 165, 165)
        elif (
            "passed" in line.lower()
            or "100.0%" in line
            or "95.0%" in line
            or "recovered=True" in line
            or "manual_triage" in line
            or "[Sync Stream]" in line
            or "[Async Stream]" in line
        ):
            color = (134, 239, 172)
        draw.text((pad_x, y), line, fill=color, font=font)
        y += line_h

    draw.rectangle([pad_x, y + 4, pad_x + 9, y + 4 + font_size], fill=(226, 232, 240))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path)


def _cdp_capture_png(ws_url: str, out_path: Path) -> bool:
    """Capture a live screenshot from Chrome DevTools WebSocket using stdlib sockets."""
    import base64
    import hashlib
    import socket
    import struct
    from urllib.parse import urlparse

    parsed = urlparse(ws_url)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or 9229
    path = parsed.path or "/"

    sock = socket.create_connection((host, port), timeout=10)
    try:
        key = base64.b64encode(os.urandom(16)).decode()
        req = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {host}:{port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        )
        sock.sendall(req.encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = sock.recv(4096)
            if not chunk:
                return False
            buf += chunk

        payload = json.dumps({
            "id": 1,
            "method": "Page.captureScreenshot",
            "params": {"format": "png"},
        }).encode()
        mask_key = os.urandom(4)
        header = bytearray([0x81])
        n = len(payload)
        if n < 126:
            header.append(0x80 | n)
        else:
            header.append(0x80 | 126)
            header.extend(struct.pack("!H", n))
        header.extend(mask_key)
        masked = bytes(b ^ mask_key[i % 4] for i, b in enumerate(payload))
        sock.sendall(bytes(header) + masked)

        def recv_exact(count: int) -> bytes:
            data = bytearray()
            while len(data) < count:
                part = sock.recv(count - len(data))
                if not part:
                    raise EOFError("WebSocket closed")
                data.extend(part)
            return bytes(data)

        for _ in range(20):
            b1, b2 = recv_exact(2)
            length = b2 & 0x7F
            if length == 126:
                length = struct.unpack("!H", recv_exact(2))[0]
            elif length == 127:
                length = struct.unpack("!Q", recv_exact(8))[0]
            if b2 & 0x80:
                _ = recv_exact(4)
            frame = recv_exact(length)
            if (b1 & 0x0F) == 1:
                msg = json.loads(frame.decode("utf-8"))
                if msg.get("id") == 1 and "result" in msg and "data" in msg["result"]:
                    out_path.write_bytes(base64.b64decode(msg["result"]["data"]))
                    return True
        return False
    finally:
        sock.close()


def capture_live_ui(out_path: Path, query: str = "?demo=1", port: int = 8014) -> bool:
    """Start FastAPI server, seed one human-override record, screenshot live React UI, and shut down."""
    browser = next((p for p in CHROME_CANDIDATES if p.exists()), None)
    if browser is None:
        return False

    if out_path.exists():
        out_path.unlink()

    log_file = ROOT / "logs" / "triage_audit.jsonl"
    if log_file.exists():
        log_file.unlink()

    proc = subprocess.Popen(
        [PY, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port)],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    chrome_proc = None
    try:
        ready = False
        for _ in range(30):
            try:
                r = httpx.get(f"http://127.0.0.1:{port}/health", timeout=1.0)
                if r.status_code == 200:
                    ready = True
                    break
            except Exception:
                time.sleep(0.25)
        if not ready:
            return False

        # Seed one human-override record so Submitted Tickets & Telemetry log are populated
        httpx.post(
            f"http://127.0.0.1:{port}/api/tickets",
            json={
                "title": "Okta MFA token rejected for alex@corp.test",
                "description": "User locked out; callback 415-555-0190.",
                "category": "access_auth",
                "priority": "high",
                "reply_draft": "We reset your MFA enrollment token. Please re-register your authenticator.",
                "ai_suggested_category": "software",
                "ai_suggested_priority": "high",
                "ai_confidence": 0.88,
                "override_reason": "Identity team handles Okta MFA resets under access_auth",
            },
            timeout=3.0,
        )

        debug_port = port + 1215
        with tempfile.TemporaryDirectory() as user_data_dir:
            chrome_proc = subprocess.Popen(
                [
                    str(browser),
                    "--headless=new",
                    "--disable-gpu",
                    f"--remote-debugging-port={debug_port}",
                    f"--user-data-dir={user_data_dir}",
                    "--window-size=1280,1040",
                    f"http://127.0.0.1:{port}/{query}",
                ],
                cwd=ROOT,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            ws_url = None
            for _ in range(25):
                try:
                    targets = httpx.get(f"http://127.0.0.1:{debug_port}/json", timeout=1.0).json()
                    page_targets = [t for t in targets if t.get("type") == "page" and "webSocketDebuggerUrl" in t]
                    if page_targets:
                        ws_url = page_targets[0]["webSocketDebuggerUrl"]
                        break
                except Exception:
                    time.sleep(0.2)
            if ws_url:
                time.sleep(2.2)
                _cdp_capture_png(ws_url, out_path)
            if chrome_proc and chrome_proc.poll() is None:
                chrome_proc.terminate()
                try:
                    chrome_proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    chrome_proc.kill()
        return out_path.exists() and out_path.stat().st_size > 10_000
    finally:
        if chrome_proc and chrome_proc.poll() is None:
            chrome_proc.kill()
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


def main() -> None:
    SHOTS_DIR.mkdir(parents=True, exist_ok=True)

    # 1. SDK Compare + Retry Demo
    rc1, out1 = run_cmd([PY, "scripts/sdk_compare.py"])
    assert rc1 == 0, out1
    compact_lines = []
    for ln in out1.splitlines():
        if '"text":' in ln and len(ln) > 95:
            compact_lines.append(ln[:92] + '..."')
        else:
            compact_lines.append(ln)
    render_terminal(
        "Day 14 | sdk-compare",
        ["$ .venv\\Scripts\\python.exe scripts/sdk_compare.py", *compact_lines],
        SHOTS_DIR / "fig1_sdk_compare.png",
        font_size=13,
    )

    # 2. Structured Outputs (5 Emails + PII Masking)
    rc2, out2 = run_cmd([PY, "scripts/extract_emails.py"])
    assert rc2 == 0, out2
    render_terminal(
        "Day 14 | structured-outputs",
        ["$ .venv\\Scripts\\python.exe scripts/extract_emails.py", *out2.splitlines()],
        SHOTS_DIR / "fig2_structured_emails.png",
        font_size=13,
    )

    # 3. Sync & Async Streaming CLI
    rc3, out3 = run_cmd([PY, "scripts/stream_responses.py"])
    assert rc3 == 0, out3
    render_terminal(
        "Day 14 | streaming",
        ["$ .venv\\Scripts\\python.exe scripts/stream_responses.py", *out3.splitlines()],
        SHOTS_DIR / "fig3_streaming_cli.png",
        font_size=15,
    )

    # 4. Live React + FastAPI Browser UI Screenshots
    ui_ok = capture_live_ui(SHOTS_DIR / "fig4_ui_triage_workbench.png", query="?demo=1", port=8014)
    ui_fb_ok = capture_live_ui(SHOTS_DIR / "fig4b_ui_fallback_outage.png", query="?demo=fallback", port=8015)
    print(f"Live UI capture status: normal={ui_ok}, fallback={ui_fb_ok}")

    # 5. API & SSE Flows
    rc_api, out_api = run_cmd([PY, "scripts/demo_api_flows.py"])
    assert rc_api == 0, out_api
    render_terminal(
        "Day 14 | api-sse-flows",
        ["$ .venv\\Scripts\\python.exe scripts/demo_api_flows.py", *out_api.splitlines()],
        SHOTS_DIR / "fig5b_api_sse_flows.png",
        font_size=14,
    )

    # 5. 20-Ticket Evaluation
    rc5, out5 = run_cmd([PY, "scripts/evaluate_triage.py"])
    assert rc5 == 0, out5
    render_terminal(
        "Day 14 | eval-20-tickets",
        ["$ .venv\\Scripts\\python.exe scripts/evaluate_triage.py", *out5.splitlines()],
        SHOTS_DIR / "fig5_eval_20_tickets.png",
        font_size=15,
    )

    # 6. Pytest + Coverage
    rc6, out6 = run_cmd([
        PY, "-m", "pytest", "-q", "--cov=app", "--cov=llm_clients", "--cov-report=term-missing"
    ])
    assert rc6 == 0, out6
    render_terminal(
        "Day 14 | tests",
        ["$ .venv\\Scripts\\python.exe -m pytest -q --cov=app --cov=llm_clients --cov-report=term-missing", *out6.splitlines()],
        SHOTS_DIR / "fig6_pytest_coverage.png",
        font_size=14,
    )

    print("All Day 14 evidence screenshots saved to screenshots/")


if __name__ == "__main__":
    main()
