"""Day 14 Activity 4: Sync and Async token streaming demonstration."""

from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from llm_clients.providers import LLMGateway


def run_sync_stream(gw: LLMGateway) -> None:
    t0 = time.perf_counter()
    print("[Sync Stream] ", end="", flush=True)
    first_chunk_ms = None
    for idx, chunk in enumerate(gw.stream_text_sync("Explain structured outputs and streaming.")):
        if idx == 0:
            first_chunk_ms = round((time.perf_counter() - t0) * 1000, 2)
        print(chunk, end="", flush=True)
    total_ms = round((time.perf_counter() - t0) * 1000, 2)
    print(f"\n  -> TTFT: {first_chunk_ms} ms | Total: {total_ms} ms")


async def run_async_stream(gw: LLMGateway) -> None:
    t0 = time.perf_counter()
    print("[Async Stream] ", end="", flush=True)
    first_chunk_ms = None
    idx = 0
    async for chunk in gw.stream_text_async("How should an agent triage a VPN outage?"):
        if idx == 0:
            first_chunk_ms = round((time.perf_counter() - t0) * 1000, 2)
        print(chunk, end="", flush=True)
        idx += 1
    total_ms = round((time.perf_counter() - t0) * 1000, 2)
    print(f"\n  -> TTFT: {first_chunk_ms} ms | Total: {total_ms} ms")


def main() -> None:
    gw = LLMGateway()
    run_sync_stream(gw)
    asyncio.run(run_async_stream(gw))


if __name__ == "__main__":
    main()
