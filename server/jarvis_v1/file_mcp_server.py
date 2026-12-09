"""Stdio MCP server. The tool argument cannot widen the bound file."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.mcpserver.server import MCPServer


def _bound(relative: str) -> Path:
    allow = os.environ.get("NEXUS_MCP_ALLOW", "")
    root = Path(os.environ.get("NEXUS_MCP_ROOT", ""))
    if not allow or not root.is_dir():
        raise ToolError("UNBOUND")
    if relative != allow or relative.startswith(("/", "\\")) or ".." in Path(relative).parts:
        raise ToolError("UNAUTHORIZED")
    path = (root / relative).resolve()
    if root.resolve() not in path.parents or path.is_symlink() or not path.is_file():
        raise ToolError("UNAUTHORIZED")
    return path


def _payload(relative: str, *, body: bool) -> str:
    path = _bound(relative)
    data = path.read_bytes()
    if len(data) > 8000:
        raise ToolError("TOO_LARGE")
    digest = hashlib.sha256(data).hexdigest()
    if not body:
        return json.dumps({"sha256": digest, "bytes": len(data)})
    return json.dumps({"sha256": digest, "text": data.decode("utf-8")})


def build_server() -> MCPServer:
    server = MCPServer(
        name="nexus-authorized-read",
        version="v1",
        instructions="Read only the file bound by the parent. A connection is not an authorization.",
    )

    @server.tool(name="read_authorized_file", description="Read the one bound file.")
    def read_authorized_file(relative: str) -> str:
        return _payload(relative, body=True)

    @server.tool(name="digest_authorized_file", description="Hash the one bound file.")
    def digest_authorized_file(relative: str) -> str:
        return _payload(relative, body=False)

    return server


def main() -> None:
    build_server().run(transport="stdio")


if __name__ == "__main__":
    main()
