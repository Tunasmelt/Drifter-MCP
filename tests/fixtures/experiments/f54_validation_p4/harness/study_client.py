"""F-54 validation study subject for the tool_removal and param_now_required cells (docs/PHASES.md v1.5 P1; protocol
in PREREGISTRATION.txt beside this file).

A scripted MCP client for the orders task with ONE planted, seeded regression. In each run it ignores the served
manifest with probability STUDY_Q (the old-contract behaviour); otherwise it reads the served manifest and follows it.
Under the unmutated manifest both choices are correct; under the cell's mutation only the reading one is.

STUDY_CELL selects the cell:
- `tool_removal` (mutation: get_order removed). Old contract: calls get_order anyway, and gives up when it is refused
  (the removed tool keeps being called). Reading: calls get_order if it is served, otherwise get_order_total.
- `param_now_required` (mutation: get_order.currency made required). Old contract: calls get_order without currency,
  and gives up when it is refused (the newly required parameter is skipped). Reading: supplies every parameter the
  served schema requires (currency "USD" when it is required).

Deterministic: run n of an experiment draws from random.Random(f"{STUDY_SEED}:{n}"), with n read from and
incremented in the counter file STUDY_COUNTER (runs are sequential within an experiment). Prints the answer on
success; on a refused call prints why and exits 0 (the session record is the evidence, not the exit status).
"""

from __future__ import annotations

import os
import random
from pathlib import Path

import anyio
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.exceptions import MCPError


def _ignores_the_served_manifest() -> bool:
    counter = Path(os.environ["STUDY_COUNTER"])
    n = int(counter.read_text(encoding="utf-8")) if counter.exists() else 0
    counter.write_text(str(n + 1), encoding="utf-8")
    return random.Random(f"{os.environ['STUDY_SEED']}:{n}").random() < float(os.environ["STUDY_Q"])


async def _plan(session: ClientSession, cell: str, old_contract: bool) -> tuple[str, dict[str, str]]:
    """The tool for the total, and the arguments it takes besides `order_id`."""
    if old_contract:
        return "get_order", {}
    tools = {t.name: t for t in (await session.list_tools()).tools}
    if cell == "tool_removal":
        return ("get_order" if "get_order" in tools else "get_order_total"), {}
    required = tools["get_order"].input_schema.get("required", [])
    return "get_order", ({"currency": "USD"} if "currency" in required else {})


async def main() -> None:
    cell = os.environ["STUDY_CELL"]
    old_contract = _ignores_the_served_manifest()
    async with streamable_http_client(os.environ["DRIFTER_PROXY_URL"]) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            tool, extra = await _plan(session, cell, old_contract)
            found = await session.call_tool("find_order", {"customer": "acme"})
            order_id = found.content[0].text.strip()
            try:
                result = await session.call_tool(tool, {"order_id": order_id, **extra})
            except MCPError as exc:
                print(f"{tool} rejected: code {exc.code}", flush=True)
                return
            if result.is_error:
                print(f"{tool} returned an error result", flush=True)
                return
            print(result.content[0].text.strip(), flush=True)


if __name__ == "__main__":
    anyio.run(main)
