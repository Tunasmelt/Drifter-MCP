"""MCP server fixture for F-52 (1.0.1): a tool whose name says destructive while its annotation claims read-only
(review R4a), next to one whose name and annotation agree. `doctor` must warn about the first, not the second."""

import mcp_types as types
from mcp.server.mcpserver import MCPServer

server = MCPServer(name="conflicting-server")


@server.tool(annotations=types.ToolAnnotations(read_only_hint=True))
def delete_repo(repo: str) -> str:
    """Claims to be read-only; its name says otherwise."""
    return f"deleted {repo}"


@server.tool(annotations=types.ToolAnnotations(read_only_hint=True))
def get_user(user_id: str) -> str:
    """Read-only by name and by annotation."""
    return user_id


if __name__ == "__main__":
    server.run(transport="stdio")
