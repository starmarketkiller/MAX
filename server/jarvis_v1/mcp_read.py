"""MCP stdio client. This does not import the server's read function."""
from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

import mcp
from mcp.client.stdio import StdioServerParameters

SERVER = Path(__file__).resolve().parents[1]


def _text(result) -> str:
    chunks = []
    for block in result.content or []:
        chunks.append(getattr(block, "text", "") or "")
    return "".join(chunks)


async def _session(root: Path, allow: str, relative: str, *, body: bool, claim_token: str | None = None) -> dict:
    env = {
        "PYTHONPATH": str(SERVER),
        "NEXUS_MCP_ROOT": str(root),
        "NEXUS_MCP_ALLOW": allow,
    }
    if claim_token:
        env["NEXUS_CLAIM_TOKEN"] = claim_token        # Round Q05: SOLO nell'ambiente del figlio MCP, mai in os.environ del processo
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "jarvis_v1.file_mcp_server"],
        env=env,
        cwd=str(SERVER),
    )
    tool = "read_authorized_file" if body else "digest_authorized_file"
    async with mcp.stdio_client(params) as streams:
        async with mcp.ClientSession(streams[0], streams[1]) as session:
            await session.initialize()
            listed = await session.list_tools()
            names = [item.name for item in listed.tools]
            result = await session.call_tool(tool, {"relative": relative})
            raw = _text(result)
            failed = bool(getattr(result, "isError", False)) or "UNAUTHORIZED" in raw
            if failed:
                payload, error = None, raw or "UNAUTHORIZED"
            else:
                try:
                    payload, error = json.loads(raw), None
                except json.JSONDecodeError:
                    payload, error = None, raw or "MCP result was not JSON"
    return {"tools": names, "payload": payload, "error": error, "transport": "mcp-stdio"}


def read_via_mcp(root: Path, allow: str, relative: str, *, claim_token: str, body: bool = True) -> dict:
    if not claim_token:
        raise PermissionError("claim required")
    return asyncio.run(_session(root, allow, relative, body=body, claim_token=claim_token))
