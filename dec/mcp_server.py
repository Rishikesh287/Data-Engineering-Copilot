"""Local stdio bridge. Only the authenticated DEC API reads workspace data."""

import asyncio
import os
import re

import httpx
from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

from dec.tools.registry import TOOLS

mcp = Server("DEC-local")


@mcp.list_tools()
async def discover():
    return [
        types.Tool(
            name=t.name,
            description=t.description,
            inputSchema=t.arguments.model_json_schema(),
            outputSchema=t.output.model_json_schema(),
            annotations=types.ToolAnnotations(readOnlyHint=True, destructiveHint=False),
        )
        for t in TOOLS.values()
    ]


@mcp.call_tool(validate_input=False)
async def call(name, arguments):
    tool = TOOLS.get(name)
    base = os.getenv("DEC_API_URL", "http://127.0.0.1:8080").rstrip("/")
    token = os.getenv("DEC_MCP_TOKEN", "")
    if (
        not tool
        or not token
        or not re.fullmatch(r"http://(?:localhost|127\.0\.0\.1)(?::[0-9]{1,5})?", base)
    ):
        raise ValueError("Unavailable local tool")
    try:
        args = tool.arguments.model_validate(arguments)
        async with (
            asyncio.timeout(tool.timeout),
            httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=tool.timeout) as client,
        ):
            response = await client.post(
                f"{base}/api/mcp/tools/{name}",
                json=args.model_dump(),
                headers={"Authorization": "Bearer " + token},
            )
            response.raise_for_status()
            return tool.output.model_validate(response.json()).model_dump()
    except Exception:  # noqa: BLE001 - return sanitized MCP error
        raise ValueError("Tool denied, invalid or unavailable") from None


async def main():
    async with stdio_server() as (reader, writer):
        await mcp.run(reader, writer, mcp.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(main())
