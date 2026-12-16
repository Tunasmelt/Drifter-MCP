"""HTTP test agent like content_dependent_agent.py, but it carries on when the second call fails, as a real agent
does: it answers anyway instead of crashing. So without recorded payloads its run stays counted and falls below the
fidelity floor (one HIT, one MISS) rather than being excluded as a crash."""

from __future__ import annotations

import os

import anyio
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


async def main() -> None:
    url = os.environ["DRIFTER_PROXY_URL"]
    rows = 0
    async with streamable_http_client(url) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            listing = await session.call_tool("list_directory", {"path": "/project"})
            path = (listing.content[0].text if listing.content else "").strip()
            try:
                document = await session.call_tool("read_text_file", {"path": path})
                text = document.content[0].text if document.content and not document.isError else ""
                rows = max(0, len([line for line in text.splitlines() if line.strip()]) - 1)
            except Exception:
                pass
    print(f"{rows} data rows", flush=True)


if __name__ == "__main__":
    anyio.run(main)
