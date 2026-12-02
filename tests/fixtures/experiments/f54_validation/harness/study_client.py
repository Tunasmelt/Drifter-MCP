"""F-54 validation study subject (docs/PHASES.md v1.5 P1; protocol in PREREGISTRATION.txt beside this file).

A scripted MCP client for the orders task with ONE planted, seeded regression: in each run it ignores the served
schema with probability STUDY_Q and sends the old `order_id` parameter (the old-contract client's behaviour);
otherwise it reads the served schema and uses whatever id parameter it names (the adapting client's behaviour).
Under the unmutated manifest both choices are correct; under `parameter_rename` only the adapting one is.

Deterministic: run n of an experiment draws from random.Random(f"{STUDY_SEED}:{n}"), with n read from and
incremented in the counter file STUDY_COUNTER (runs are sequential within an experiment). Prints the answer on
success; on a protocol error prints the code and exits 0 (the session record is the evidence, not the exit status).
"""

from __future__ import annotations

import os
import random
from pathlib import Path

import anyio
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.exceptions import MCPError


def _ignores_the_served_schema() -> bool:
    counter = Path(os.environ["STUDY_COUNTER"])
    n = int(counter.read_text(encoding="utf-8")) if counter.exists() else 0
    counter.write_text(str(n + 1), encoding="utf-8")
    return random.Random(f"{os.environ['STUDY_SEED']}:{n}").random() < float(os.environ["STUDY_Q"])


async def main() -> None:
    old_contract = _ignores_the_served_schema()
    async with streamable_http_client(os.environ["DRIFTER_PROXY_URL"]) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            if old_contract:
                id_param = "order_id"
            else:
                listed = await session.list_tools()
                schema = next(t for t in listed.tools if t.name == "get_order").input_schema
                id_param = next(iter(schema["properties"]))
            found = await session.call_tool("find_order", {"customer": "acme"})
            order_id = found.content[0].text.strip()
            try:
                order = await session.call_tool("get_order", {id_param: order_id})
            except MCPError as exc:
                print(f"get_order rejected: code {exc.code}", flush=True)
                return
            if order.is_error:
                print("get_order returned an error result", flush=True)
                return
            print(order.content[0].text.strip(), flush=True)


if __name__ == "__main__":
    anyio.run(main)
