"""Controlled MCP server for the F-54 validation study's tool_removal and param_now_required cells
(docs/PHASES.md v1.5 P1; protocol in PREREGISTRATION.txt beside this file).

tests/fixtures/orders_server.py has no optional parameter (nothing for param_now_required to require) and no second
way to the total (an agent that adapts to tool_removal could only give up). This server adds exactly those two:

- `find_order(customer)` -- returns an order id the caller cannot guess.
- `get_order(order_id, currency="USD")` -- the corpus path's tool. `currency` is optional: param_now_required
  `--param get_order.currency` makes it required.
- `get_order_total(order_id)` -- a second way to the same total, recorded in the corpus but not on its most frequent
  path: what an agent that adapts to `tool_removal --tool get_order` should use.

Standalone script, spawned as a real subprocess. Data is fixed and synthetic.
"""

from mcp.server.mcpserver import MCPServer

ORDERS = {"acme": ("ord-7f3a91", 1240)}
TOTALS = {order_id: total for order_id, total in ORDERS.values()}

server = MCPServer(name="study-orders-server")


def _answer(order_id: str) -> str:
    if order_id not in TOTALS:
        raise ValueError(f"unknown order id {order_id!r}")
    return f"order {order_id} total: {TOTALS[order_id]} dollars"


@server.tool()
def find_order(customer: str) -> str:
    """Find the most recent order for a customer. Returns its order id."""
    found = ORDERS.get(customer.lower())
    if found is None:
        raise ValueError(f"no order for customer {customer!r}")
    return found[0]


@server.tool()
def get_order(order_id: str, currency: str = "USD") -> str:
    """Get an order's total, in whole dollars, by its order id."""
    if currency != "USD":
        raise ValueError(f"unsupported currency {currency!r}")
    return _answer(order_id)


@server.tool()
def get_order_total(order_id: str) -> str:
    """The total of an order, in whole dollars."""
    return _answer(order_id)


if __name__ == "__main__":
    server.run(transport="stdio")
